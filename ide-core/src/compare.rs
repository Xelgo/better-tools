use pyo3::prelude::*;
use pyo3::types::PyBytes;
use roxmltree::{Document, Node};
use std::{fs, path::PathBuf};

fn equal_text(a: &[u8], b: &[u8]) -> bool {
    fn bytes(data: &[u8]) -> impl Iterator<Item = u8> + '_ {
        let data = data.strip_prefix(b"\xef\xbb\xbf").unwrap_or(data);
        data.iter()
            .enumerate()
            .filter_map(move |(i, &c)| (c != b'\r' || data.get(i + 1) != Some(&b'\n')).then_some(c))
    }
    bytes(a).eq(bytes(b))
}

type Pair = (String, bool, bool);
type Difference = (String, Option<Py<PyBytes>>, Option<Py<PyBytes>>);

#[pyfunction]
pub fn different(
    py: Python<'_>,
    left: PathBuf,
    right: PathBuf,
    pairs: Vec<Pair>,
) -> PyResult<Vec<Difference>> {
    let changed = py.detach(|| -> std::io::Result<_> {
        let mut changed = Vec::new();
        for (name, local, incoming) in pairs {
            let a = local.then(|| fs::read(left.join(&name))).transpose()?;
            let b = incoming.then(|| fs::read(right.join(&name))).transpose()?;
            if a == b {
                continue;
            }
            if let (Some(a), Some(b)) = (&a, &b) {
                let lower = name.to_ascii_lowercase();
                if (lower.ends_with(".xml") || lower.ends_with(".bsl"))
                    && !a.is_empty()
                    && !b.is_empty()
                    && equal_text(a, b)
                {
                    continue;
                }
            }
            changed.push((name, a, b));
        }
        Ok(changed)
    })?;
    let bytes = |data: Vec<u8>| PyBytes::new(py, &data).unbind();
    Ok(changed
        .into_iter()
        .map(|(name, a, b)| (name, a.map(bytes), b.map(bytes)))
        .collect())
}

// ElementTree ignores tails in normalized(), keeps leaf whitespace, and
// compares expanded names rather than namespace prefixes or attribute order.
fn text(node: Node<'_, '_>) -> String {
    let mut value = String::new();
    for child in node.children() {
        if child.is_element() {
            if value.trim().is_empty() {
                value.clear();
            }
            break;
        }
        if child.is_text() {
            value.push_str(child.text().unwrap_or(""));
        }
    }
    value
}

fn compare(x: Node<'_, '_>, y: Node<'_, '_>, pos: &mut String, changed: &mut Vec<String>) -> bool {
    let mut different = x.tag_name() != y.tag_name()
        || text(x) != text(y)
        || x.attributes().len() != y.attributes().len()
        || x.attributes().any(|a| {
            let value = match a.namespace() {
                Some(ns) => y.attribute((ns, a.name())),
                None => y.attribute(a.name()),
            };
            value != Some(a.value())
        });
    let mut right = y.children().filter(Node::is_element);
    let prefix = pos.len();
    for (i, child) in x.children().filter(Node::is_element).enumerate() {
        let Some(other) = right.next() else {
            different = true;
            break;
        };
        use std::fmt::Write;
        write!(pos, ".{i}").unwrap();
        different |= compare(child, other, pos, changed);
        pos.truncate(prefix);
    }
    different |= right.next().is_some();
    if different {
        changed.push(pos.clone());
    }
    different
}

fn parse(data: &[u8]) -> Option<Document<'_>> {
    let xml = std::str::from_utf8(data)
        .ok()?
        .trim_start_matches('\u{feff}');
    if let Some(decl) = xml.strip_prefix("<?xml") {
        let header = decl.split_once("?>")?.0.to_ascii_lowercase();
        if header.contains("encoding") && !header.contains("utf-8") {
            return None;
        }
    }
    Document::parse(xml).ok()
}

type Children = std::collections::HashMap<Option<String>, Option<String>>;
type Version = (String, String, String, Option<Children>);

#[pyfunction]
pub fn versions(py: Python<'_>, text: &str) -> Option<Vec<Version>> {
    py.detach(|| {
        let doc = Document::parse(text).ok()?;
        let root = doc.root_element();
        if root.tag_name().name() != "ConfigDumpInfo" {
            return None;
        }
        let entries = root
            .children()
            .find(|n| n.tag_name().name() == "ConfigVersions")?;
        entries
            .children()
            .filter(Node::is_element)
            .map(|item| {
                let children = item.first_element_child().map(|_| {
                    item.descendants()
                        .skip(1)
                        .filter(|n| n.tag_name().name() == "Metadata")
                        .map(|n| {
                            (
                                n.attribute("id").map(str::to_owned),
                                n.attribute("name").map(str::to_owned),
                            )
                        })
                        .collect()
                });
                Some((
                    item.attribute("name")?.to_owned(),
                    item.attribute("id")?.to_owned(),
                    item.attribute("configVersion")?.to_owned(),
                    children,
                ))
            })
            .collect()
    })
}

#[pyfunction]
pub fn xml_changes(py: Python<'_>, left: &[u8], right: &[u8]) -> Option<Vec<String>> {
    py.detach(|| {
        let a = parse(left)?;
        let b = parse(right)?;
        let mut changed = Vec::new();
        compare(
            a.root_element(),
            b.root_element(),
            &mut "0".to_owned(),
            &mut changed,
        );
        Some(changed)
    })
}
