//! Single worker, one incremental index. UTF-16 keeps JS substring semantics.
//! Normalization is shared with highlighting and the metadata query parser.
use std::cell::RefCell;

#[derive(Default)]
struct Row {
    kind: u32,
    label: Vec<u16>,
    tip: Vec<u16>,
}

#[derive(Default)]
struct Index {
    input: Vec<u16>,
    rows: Vec<Row>,
    hits: Vec<u8>,
    // A missing bit rules out a substring. Collisions only require an extra exact check.
    masks: Vec<u64>,
}

fn mask(s: &[u16]) -> u64 {
    s.windows(2).fold(0, |bits, pair| {
        bits | (1 << ((pair[0] as u32 * 31 + pair[1] as u32) & 63))
    })
}

fn contains(s: &[u16], term: &[u16]) -> bool {
    term.is_empty()
        || s.windows(term.len())
            .any(|part| part[0] == term[0] && part == term)
}

thread_local! {
    static INDEX: RefCell<Index> = RefCell::default();
}

// The worker writes exactly len UTF-16 units before calling put or search.
// Pointers are valid only until the next exported call.
#[no_mangle]
pub extern "C" fn reserve(len: usize) -> *mut u16 {
    INDEX.with_borrow_mut(|index| {
        index.input.resize(len, 0);
        index.input.as_mut_ptr()
    })
}

#[no_mangle]
pub extern "C" fn put(id: usize, kind: u32, split: usize) {
    INDEX.with_borrow_mut(|index| {
        if id >= index.rows.len() {
            index.rows.resize_with(id + 1, Row::default);
            index.masks.resize(id + 1, 0);
        }
        let (label, tip) = index.input.split_at(split);
        index.masks[id] = mask(label) | mask(tip);
        index.rows[id] = Row {
            kind,
            label: label.to_vec(),
            tip: tip.to_vec(),
        };
    });
}

#[no_mangle]
pub extern "C" fn search(kind: u32, hints: bool) -> *const u8 {
    INDEX.with_borrow_mut(|index| {
        let term = &index.input;
        let required = mask(term);
        index.hits.resize(index.rows.len(), 0);
        index.hits.fill(0);
        for (id, &bits) in index.masks.iter().enumerate() {
            if bits & required != required {
                continue;
            }
            let row = &index.rows[id];
            if (kind != 0 && row.kind != kind) || (hints && row.kind == 0) {
                continue;
            }
            index.hits[id] = if hints {
                if row.label == *term {
                    3
                } else if row.label.starts_with(term) {
                    2
                } else if contains(&row.label, term) {
                    1
                } else {
                    0
                }
            } else if kind != 0 && row.label == *term {
                3
            } else if contains(&row.label, term) {
                1
            } else if kind == 0 && contains(&row.tip, term) {
                2
            } else {
                0
            };
        }
        index.hits.as_ptr()
    })
}
