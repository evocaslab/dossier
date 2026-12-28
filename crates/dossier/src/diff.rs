//! Unified diff matching Python's `difflib.unified_diff`.

use std::collections::{HashMap, HashSet};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Tag {
    Replace,
    Delete,
    Insert,
    Equal,
}

#[derive(Debug, Clone, Copy)]
struct Opcode {
    tag: Tag,
    old_start: usize,
    old_end: usize,
    new_start: usize,
    new_end: usize,
}

fn build_b2j<'a>(new: &[&'a str]) -> HashMap<&'a str, Vec<usize>> {
    let mut b2j: HashMap<&'a str, Vec<usize>> = HashMap::new();
    for (idx, &elt) in new.iter().enumerate() {
        b2j.entry(elt).or_default().push(idx);
    }
    let count = new.len();
    if count >= 200 {
        let ntest = count / 100 + 1;
        let popular: HashSet<&str> = b2j
            .iter()
            .filter(|(_, idxs)| idxs.len() > ntest)
            .map(|(&elt, _)| elt)
            .collect();
        for elt in popular {
            b2j.remove(elt);
        }
    }
    b2j
}

fn lines_equal(old: &[&str], old_idx: usize, new: &[&str], new_idx: usize) -> bool {
    old.get(old_idx) == new.get(new_idx)
}

fn find_longest_match(
    old: &[&str],
    new: &[&str],
    b2j: &HashMap<&str, Vec<usize>>,
    old_lo: usize,
    old_hi: usize,
    new_lo: usize,
    new_hi: usize,
) -> (usize, usize, usize) {
    let mut best_old = old_lo;
    let mut best_new = new_lo;
    let mut best_len = 0;
    let mut j2len: HashMap<usize, usize> = HashMap::new();
    for (old_idx, &elt) in old.iter().enumerate().take(old_hi).skip(old_lo) {
        let mut next_j2len: HashMap<usize, usize> = HashMap::new();
        if let Some(indices) = b2j.get(elt) {
            for &new_idx in indices {
                if new_idx < new_lo {
                    continue;
                }
                if new_idx >= new_hi {
                    break;
                }
                let prev = new_idx
                    .checked_sub(1)
                    .and_then(|pj| j2len.get(&pj).copied())
                    .unwrap_or(0);
                let run_len = prev + 1;
                next_j2len.insert(new_idx, run_len);
                if run_len > best_len {
                    best_old = old_idx + 1 - run_len;
                    best_new = new_idx + 1 - run_len;
                    best_len = run_len;
                }
            }
        }
        j2len = next_j2len;
    }
    while best_old > old_lo
        && best_new > new_lo
        && lines_equal(old, best_old - 1, new, best_new - 1)
    {
        best_old -= 1;
        best_new -= 1;
        best_len += 1;
    }
    while best_old + best_len < old_hi
        && best_new + best_len < new_hi
        && lines_equal(old, best_old + best_len, new, best_new + best_len)
    {
        best_len += 1;
    }
    (best_old, best_new, best_len)
}

fn matching_blocks(old: &[&str], new: &[&str]) -> Vec<(usize, usize, usize)> {
    let b2j = build_b2j(new);
    let mut queue = vec![(0, old.len(), 0, new.len())];
    let mut blocks = Vec::new();
    while let Some((old_lo, old_hi, new_lo, new_hi)) = queue.pop() {
        let (old_start, new_start, match_len) =
            find_longest_match(old, new, &b2j, old_lo, old_hi, new_lo, new_hi);
        if match_len > 0 {
            blocks.push((old_start, new_start, match_len));
            if old_lo < old_start && new_lo < new_start {
                queue.push((old_lo, old_start, new_lo, new_start));
            }
            if old_start + match_len < old_hi && new_start + match_len < new_hi {
                queue.push((
                    old_start + match_len,
                    old_hi,
                    new_start + match_len,
                    new_hi,
                ));
            }
        }
    }
    blocks.sort_unstable();
    let mut non_adjacent: Vec<(usize, usize, usize)> = Vec::new();
    let (mut prev_old, mut prev_new, mut prev_len) = (0, 0, 0);
    for (cur_old, cur_new, cur_len) in blocks {
        if prev_old + prev_len == cur_old && prev_new + prev_len == cur_new {
            prev_len += cur_len;
        } else {
            if prev_len > 0 {
                non_adjacent.push((prev_old, prev_new, prev_len));
            }
            (prev_old, prev_new, prev_len) = (cur_old, cur_new, cur_len);
        }
    }
    if prev_len > 0 {
        non_adjacent.push((prev_old, prev_new, prev_len));
    }
    non_adjacent.push((old.len(), new.len(), 0));
    non_adjacent
}

fn opcodes(old: &[&str], new: &[&str]) -> Vec<Opcode> {
    let mut old_pos = 0;
    let mut new_pos = 0;
    let mut answer = Vec::new();
    for (match_old, match_new, size) in matching_blocks(old, new) {
        let tag = match (old_pos < match_old, new_pos < match_new) {
            (true, true) => Some(Tag::Replace),
            (true, false) => Some(Tag::Delete),
            (false, true) => Some(Tag::Insert),
            (false, false) => None,
        };
        if let Some(tag) = tag {
            answer.push(Opcode {
                tag,
                old_start: old_pos,
                old_end: match_old,
                new_start: new_pos,
                new_end: match_new,
            });
        }
        old_pos = match_old + size;
        new_pos = match_new + size;
        if size > 0 {
            answer.push(Opcode {
                tag: Tag::Equal,
                old_start: match_old,
                old_end: old_pos,
                new_start: match_new,
                new_end: new_pos,
            });
        }
    }
    answer
}

fn grouped_opcodes(old: &[&str], new: &[&str], context: usize) -> Vec<Vec<Opcode>> {
    let mut codes = opcodes(old, new);
    if codes.is_empty() {
        codes.push(Opcode {
            tag: Tag::Equal,
            old_start: 0,
            old_end: 0,
            new_start: 0,
            new_end: 0,
        });
    }
    if let Some(first) = codes.first_mut()
        && first.tag == Tag::Equal
    {
        first.old_start = first.old_start.max(first.old_end.saturating_sub(context));
        first.new_start = first.new_start.max(first.new_end.saturating_sub(context));
    }
    if let Some(last) = codes.last_mut()
        && last.tag == Tag::Equal
    {
        last.old_end = last.old_end.min(last.old_start + context);
        last.new_end = last.new_end.min(last.new_start + context);
    }
    let span_limit = context + context;
    let mut groups = Vec::new();
    let mut group = Vec::new();
    for mut code in codes {
        if code.tag == Tag::Equal && code.old_end - code.old_start > span_limit {
            group.push(Opcode {
                tag: code.tag,
                old_start: code.old_start,
                old_end: code.old_end.min(code.old_start + context),
                new_start: code.new_start,
                new_end: code.new_end.min(code.new_start + context),
            });
            groups.push(group);
            group = Vec::new();
            code.old_start = code.old_start.max(code.old_end.saturating_sub(context));
            code.new_start = code.new_start.max(code.new_end.saturating_sub(context));
        }
        group.push(code);
    }
    let only_equal = matches!(group.as_slice(), [Opcode { tag: Tag::Equal, .. }]);
    if !group.is_empty() && !only_equal {
        groups.push(group);
    }
    groups
}

fn format_range_unified(start: usize, stop: usize) -> String {
    let length = stop - start;
    if length == 1 {
        return format!("{}", start + 1);
    }
    if length == 0 {
        return format!("{start},0");
    }
    format!("{},{length}", start + 1)
}

fn finish_line(line: String) -> String {
    if line.ends_with('\n') {
        line
    } else {
        format!("{line}\n\\ No newline at end of file\n")
    }
}

/// Render a unified diff between `old` and `new` with `fromfile` and `tofile` headers.
#[must_use]
pub fn unified_diff(old: &[&str], new: &[&str], fromfile: &str, tofile: &str) -> String {
    let mut out = Vec::new();
    let mut started = false;
    for group in grouped_opcodes(old, new, 3) {
        if !started {
            started = true;
            out.push(format!("--- {fromfile}\n"));
            out.push(format!("+++ {tofile}\n"));
        }
        if let (Some(first), Some(last)) = (group.first(), group.last()) {
            let file1_range = format_range_unified(first.old_start, last.old_end);
            let file2_range = format_range_unified(first.new_start, last.new_end);
            out.push(format!("@@ -{file1_range} +{file2_range} @@\n"));
        }
        for code in group {
            if code.tag == Tag::Equal {
                for &line in old.get(code.old_start..code.old_end).unwrap_or_default() {
                    out.push(finish_line(format!(" {line}")));
                }
                continue;
            }
            if matches!(code.tag, Tag::Replace | Tag::Delete) {
                for &line in old.get(code.old_start..code.old_end).unwrap_or_default() {
                    out.push(finish_line(format!("-{line}")));
                }
            }
            if matches!(code.tag, Tag::Replace | Tag::Insert) {
                for &line in new.get(code.new_start..code.new_end).unwrap_or_default() {
                    out.push(finish_line(format!("+{line}")));
                }
            }
        }
    }
    out.concat()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn renders_unified_diff_with_no_newline() {
        let old: Vec<&str> = "one\ntwo\n".split_inclusive('\n').collect();
        let new: Vec<&str> = "one\nthree".split_inclusive('\n').collect();
        let diff = unified_diff(&old, &new, "a/f.txt", "b/f.txt");
        assert_eq!(
            diff,
            "--- a/f.txt\n+++ b/f.txt\n@@ -1,2 +1,2 @@\n one\n-two\n+three\n\\ No newline at end of file\n"
        );
    }

    #[test]
    fn empty_diff_for_equal_inputs() {
        let old: Vec<&str> = "a\nb\n".split_inclusive('\n').collect();
        assert_eq!(unified_diff(&old, &old, "a/x", "b/x"), "");
    }
}
