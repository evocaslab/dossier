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
    i1: usize,
    i2: usize,
    j1: usize,
    j2: usize,
}

fn build_b2j<'a>(b: &[&'a str]) -> HashMap<&'a str, Vec<usize>> {
    let mut b2j: HashMap<&'a str, Vec<usize>> = HashMap::new();
    for (i, &elt) in b.iter().enumerate() {
        b2j.entry(elt).or_default().push(i);
    }
    let n = b.len();
    if n >= 200 {
        let ntest = n / 100 + 1;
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

fn find_longest_match(
    a: &[&str],
    b: &[&str],
    b2j: &HashMap<&str, Vec<usize>>,
    alo: usize,
    ahi: usize,
    blo: usize,
    bhi: usize,
) -> (usize, usize, usize) {
    let mut besti = alo;
    let mut bestj = blo;
    let mut bestsize = 0;
    let mut j2len: HashMap<usize, usize> = HashMap::new();
    for (i, &elt) in a.iter().enumerate().take(ahi).skip(alo) {
        let mut newj2len: HashMap<usize, usize> = HashMap::new();
        if let Some(indices) = b2j.get(elt) {
            for &j in indices {
                if j < blo {
                    continue;
                }
                if j >= bhi {
                    break;
                }
                let prev = j
                    .checked_sub(1)
                    .and_then(|pj| j2len.get(&pj).copied())
                    .unwrap_or(0);
                let k = prev + 1;
                newj2len.insert(j, k);
                if k > bestsize {
                    besti = i + 1 - k;
                    bestj = j + 1 - k;
                    bestsize = k;
                }
            }
        }
        j2len = newj2len;
    }
    while besti > alo && bestj > blo && a.get(besti - 1) == b.get(bestj - 1) {
        besti -= 1;
        bestj -= 1;
        bestsize += 1;
    }
    while besti + bestsize < ahi
        && bestj + bestsize < bhi
        && a.get(besti + bestsize) == b.get(bestj + bestsize)
    {
        bestsize += 1;
    }
    (besti, bestj, bestsize)
}

fn matching_blocks(a: &[&str], b: &[&str]) -> Vec<(usize, usize, usize)> {
    let b2j = build_b2j(b);
    let mut queue = vec![(0, a.len(), 0, b.len())];
    let mut blocks = Vec::new();
    while let Some((alo, ahi, blo, bhi)) = queue.pop() {
        let (i, j, k) = find_longest_match(a, b, &b2j, alo, ahi, blo, bhi);
        if k > 0 {
            blocks.push((i, j, k));
            if alo < i && blo < j {
                queue.push((alo, i, blo, j));
            }
            if i + k < ahi && j + k < bhi {
                queue.push((i + k, ahi, j + k, bhi));
            }
        }
    }
    blocks.sort_unstable();
    let mut non_adjacent: Vec<(usize, usize, usize)> = Vec::new();
    let (mut i1, mut j1, mut k1) = (0, 0, 0);
    for (i2, j2, k2) in blocks {
        if i1 + k1 == i2 && j1 + k1 == j2 {
            k1 += k2;
        } else {
            if k1 > 0 {
                non_adjacent.push((i1, j1, k1));
            }
            (i1, j1, k1) = (i2, j2, k2);
        }
    }
    if k1 > 0 {
        non_adjacent.push((i1, j1, k1));
    }
    non_adjacent.push((a.len(), b.len(), 0));
    non_adjacent
}

fn opcodes(a: &[&str], b: &[&str]) -> Vec<Opcode> {
    let mut i = 0;
    let mut j = 0;
    let mut answer = Vec::new();
    for (ai, bj, size) in matching_blocks(a, b) {
        let tag = match (i < ai, j < bj) {
            (true, true) => Some(Tag::Replace),
            (true, false) => Some(Tag::Delete),
            (false, true) => Some(Tag::Insert),
            (false, false) => None,
        };
        if let Some(tag) = tag {
            answer.push(Opcode {
                tag,
                i1: i,
                i2: ai,
                j1: j,
                j2: bj,
            });
        }
        i = ai + size;
        j = bj + size;
        if size > 0 {
            answer.push(Opcode {
                tag: Tag::Equal,
                i1: ai,
                i2: i,
                j1: bj,
                j2: j,
            });
        }
    }
    answer
}

fn grouped_opcodes(a: &[&str], b: &[&str], n: usize) -> Vec<Vec<Opcode>> {
    let mut codes = opcodes(a, b);
    if codes.is_empty() {
        codes.push(Opcode {
            tag: Tag::Equal,
            i1: 0,
            i2: 0,
            j1: 0,
            j2: 0,
        });
    }
    if let Some(first) = codes.first_mut()
        && first.tag == Tag::Equal
    {
        first.i1 = first.i1.max(first.i2.saturating_sub(n));
        first.j1 = first.j1.max(first.j2.saturating_sub(n));
    }
    if let Some(last) = codes.last_mut()
        && last.tag == Tag::Equal
    {
        last.i2 = last.i2.min(last.i1 + n);
        last.j2 = last.j2.min(last.j1 + n);
    }
    let nn = n + n;
    let mut groups = Vec::new();
    let mut group = Vec::new();
    for mut code in codes {
        if code.tag == Tag::Equal && code.i2 - code.i1 > nn {
            group.push(Opcode {
                tag: code.tag,
                i1: code.i1,
                i2: code.i2.min(code.i1 + n),
                j1: code.j1,
                j2: code.j2.min(code.j1 + n),
            });
            groups.push(group);
            group = Vec::new();
            code.i1 = code.i1.max(code.i2.saturating_sub(n));
            code.j1 = code.j1.max(code.j2.saturating_sub(n));
        }
        group.push(code);
    }
    if !group.is_empty() && !(group.len() == 1 && group[0].tag == Tag::Equal) {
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

/// Render a unified diff between `a` and `b` with `fromfile` and `tofile` headers.
#[must_use]
pub fn unified_diff(a: &[&str], b: &[&str], fromfile: &str, tofile: &str) -> String {
    let mut out = Vec::new();
    let mut started = false;
    for group in grouped_opcodes(a, b, 3) {
        if !started {
            started = true;
            out.push(format!("--- {fromfile}\n"));
            out.push(format!("+++ {tofile}\n"));
        }
        if let (Some(first), Some(last)) = (group.first(), group.last()) {
            let file1_range = format_range_unified(first.i1, last.i2);
            let file2_range = format_range_unified(first.j1, last.j2);
            out.push(format!("@@ -{file1_range} +{file2_range} @@\n"));
        }
        for code in group {
            if code.tag == Tag::Equal {
                for &line in a.get(code.i1..code.i2).unwrap_or_default() {
                    out.push(finish_line(format!(" {line}")));
                }
                continue;
            }
            if matches!(code.tag, Tag::Replace | Tag::Delete) {
                for &line in a.get(code.i1..code.i2).unwrap_or_default() {
                    out.push(finish_line(format!("-{line}")));
                }
            }
            if matches!(code.tag, Tag::Replace | Tag::Insert) {
                for &line in b.get(code.j1..code.j2).unwrap_or_default() {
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
        let a: Vec<&str> = "one\ntwo\n".split_inclusive('\n').collect();
        let b: Vec<&str> = "one\nthree".split_inclusive('\n').collect();
        let diff = unified_diff(&a, &b, "a/f.txt", "b/f.txt");
        assert_eq!(
            diff,
            "--- a/f.txt\n+++ b/f.txt\n@@ -1,2 +1,2 @@\n one\n-two\n+three\n\\ No newline at end of file\n"
        );
    }

    #[test]
    fn empty_diff_for_equal_inputs() {
        let a: Vec<&str> = "a\nb\n".split_inclusive('\n').collect();
        assert_eq!(unified_diff(&a, &a, "a/x", "b/x"), "");
    }
}
