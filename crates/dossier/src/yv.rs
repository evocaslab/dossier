//! Helpers over the loaded YAML values, for what Python does with a plain `dict` or `list`.

use needs_core::yaml::{Mapping, Value};

use crate::error::{Error, Result};

/// The key-value pairs of a mapping, in order.
#[must_use]
pub fn pairs(map: &Mapping) -> Vec<(&Value, &Value)> {
    map.keys().zip(map.values()).collect()
}

/// The text of a value, when it is a string.
#[must_use]
pub fn text(value: Option<&Value>) -> Option<&str> {
    match value {
        Some(Value::Str(text)) => Some(text),
        _ => None,
    }
}

/// `value` when it is a mapping.
#[must_use]
pub fn map(value: Option<&Value>) -> Option<&Mapping> {
    value.and_then(Value::as_map)
}

/// `data.get(True)`: the value under a key that Python's `==` calls true (`True`, `1`, `1.0`).
#[must_use]
pub fn get_true(map: &Mapping) -> Option<&Value> {
    pairs(map)
        .into_iter()
        .find(|(key, _)| key.equals_one())
        .map(|(_, value)| value)
}

/// `str(value)` of a present value, or `default` for a missing key.
#[must_use]
pub fn py_str_or(value: Option<&Value>, default: &str) -> String {
    value.map_or_else(|| default.to_owned(), Value::py_str)
}

/// The mappings among the items of a list; anything else gives none.
#[must_use]
pub fn dicts(value: Option<&Value>) -> Vec<&Mapping> {
    value
        .and_then(Value::as_seq)
        .map(|items| items.iter().filter_map(Value::as_map).collect())
        .unwrap_or_default()
}

/// What `for x in value` yields.
///
/// # Errors
///
/// The value is not iterable (Python raises `TypeError`).
pub fn iterate(value: &Value) -> Result<Vec<Value>> {
    match value {
        Value::Seq(items) => Ok(items.clone()),
        Value::Str(text) => Ok(text.chars().map(|c| Value::Str(c.to_string())).collect()),
        Value::Map(map) => Ok(map.keys().cloned().collect()),
        other => Err(Error::crash(format!(
            "TypeError: {} is not iterable",
            other.py_repr()
        ))),
    }
}

/// `value or []` iterated: a false value gives nothing.
///
/// # Errors
///
/// A true value that is not iterable.
pub fn iterate_or_empty(value: Option<&Value>) -> Result<Vec<Value>> {
    match value {
        Some(value) if value.truthy() => iterate(value),
        _ => Ok(Vec::new()),
    }
}
