//! Git panel protocol. The reader supplies the absolute Git path, safe config
//! overrides and environment. Never take executable names or flags from JSON.
use serde_json::{json, Value};
use std::collections::HashMap;
use std::ffi::OsString;
use std::io::{self, Read};
use std::path::{Component, Path};
use std::process::{Command, Stdio};

type Result<T> = std::result::Result<T, String>;
const LIMIT: usize = 64 * 1024 * 1024;

struct Git {
    binary: OsString,
    prefix: Vec<OsString>,
}

impl Git {
    fn run(&self, args: &[&str]) -> Result<String> {
        let mut command = Command::new(&self.binary);
        command.args(&self.prefix).args(args).stdin(Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000); // CREATE_NO_WINDOW
        }
        let output = command.output().map_err(|e| e.to_string())?;
        if !output.status.success() && !(args.contains(&"--no-index") && output.status.code() == Some(1)) {
            let error = if output.stderr.is_empty() { output.stdout } else { output.stderr };
            return Err(String::from_utf8_lossy(&error).trim().to_string());
        }
        if output.stdout.len() > LIMIT {
            return Err("Git output exceeds 64 MiB".into());
        }
        Ok(String::from_utf8_lossy(&output.stdout).into_owned())
    }

    fn diff(&self, staged: bool, options: &[&str], path: &str) -> Result<String> {
        let mut args = vec!["diff", "--no-ext-diff", "--no-textconv", "--ignore-submodules=dirty",
                            "--no-color", "--relative", "--find-renames"];
        if staged {
            args.push("--cached");
        }
        args.extend(options);
        args.extend(["--", path]);
        self.run(&args)
    }

    fn file_diff(&self, path: &str, staged: bool) -> Result<Value> {
        let mut text = self.diff(staged, &[], path)?;
        if !staged && text.is_empty() && !self.run(&["ls-files", "--others", "--exclude-standard", "-z", "--", path])?.is_empty() {
            text = self.run(&["diff", "--no-index", "--no-ext-diff", "--no-textconv", "--no-color", "--", "/dev/null", path])?;
        }
        Ok(json!({"text": text}))
    }

    fn branches(&self, current: &str) -> Result<Vec<Value>> {
        let refs = self.run(&["for-each-ref", "--format=%(refname:strip=2)%00%(objectname)%00%(upstream:short)", "refs/heads"])?;
        Ok(refs.lines().filter_map(|line| {
            let mut fields = line.split('\0');
            let name = fields.next()?;
            let hash = fields.next()?;
            let upstream = fields.next()?;
            Some(json!({"name":name, "isCurrent":name == current, "hash":hash, "trackingBranchName":upstream}))
        }).collect())
    }

    fn commits(&self) -> Result<Vec<Value>> {
        let log = self.run(&["log", "--no-ext-diff", "--no-textconv", "--no-show-signature", "--no-color",
                             "--max-count=100", "--format=%H%x00%P%x00%an%x00%at%x00%s"])?;
        Ok(log.lines().filter_map(|line| {
            let mut fields = line.splitn(5, '\0');
            let hash = fields.next()?;
            let parents: Vec<_> = fields.next()?.split_whitespace().collect();
            let author = fields.next()?;
            let time = fields.next()?.parse::<i64>().ok()?.saturating_mul(1000);
            let subject = fields.next()?;
            Some(json!({"hash":hash, "parentHashes":parents, "authorName":author, "authoredAtMs":time, "subject":subject}))
        }).collect())
    }

    fn status(&self) -> Result<Value> {
        let repo = self.run(&["rev-parse", "--show-toplevel"])?;
        let prefix = self.run(&["rev-parse", "--show-prefix"])?;
        let status = self.run(&["status", "--ignore-submodules=dirty", "--porcelain=v2", "-z",
                                "--branch", "--untracked-files=all", "--renames", "--", "."])?;
        let mut snapshot = Snapshot::parse(&status, prefix.trim_end_matches(['\r', '\n']))?;
        for row in &mut snapshot.work {
            if row["isUntracked"] == true {
                let path = Path::new(row["workspaceRelativePath"].as_str().unwrap_or_default());
                row["added"] = json!(new_lines(path).unwrap_or_default());
            }
        }
        for (staged, rows) in [(true, &mut snapshot.index), (false, &mut snapshot.work)] {
            if rows.iter().any(|row| row["isUntracked"] == false) {
                let stats = self.diff(staged, &["--numstat", "-z"], ".")?;
                apply_stats(rows, &stats);
            }
        }
        let branches = self.branches(snapshot.branch)?;
        let commits = if snapshot.oid == "(initial)" { vec![] } else { self.commits()? };
        Ok(json!({
            "summary": {
                "repoRoot":repo.trim_end_matches(['\r','\n']), "branchName":snapshot.branch,
                "trackingBranchName":snapshot.tracking, "ahead":snapshot.ahead, "behind":snapshot.behind,
                "isGitAvailable":true, "isRepository":true,
                "headRefType": if snapshot.branch.is_empty() {"detached"} else {"branch"}
            },
            "branches":branches, "commits":commits,
            "stagedChanges":snapshot.index, "unstagedChanges":snapshot.work,
        }))
    }

    fn push(&self) -> Result<Value> {
        let name = self.run(&["symbolic-ref", "--short", "HEAD"])?;
        let branch = name.trim();
        let reference = format!("refs/heads/{branch}");
        let upstream = self.run(&["for-each-ref", "--format=%(upstream:remotename)", &reference])?;
        let remotes = self.run(&["remote"])?;
        let remote = if upstream.trim().is_empty() {
            let mut options = remotes.lines();
            match (options.next(), options.next()) {
                (Some(only), None) => only,
                _ => "origin",
            }
        } else {
            upstream.trim()
        };
        let first = upstream.trim().is_empty();
        if first {
            self.run(&["push", "--set-upstream", "--", remote, branch])?;
        } else {
            self.run(&["push"])?;
        }
        let tracking = self.run(&["for-each-ref", "--format=%(upstream:short)", &reference])?;
        Ok(json!({"branchName":branch, "remoteName":remote, "setUpstream":first,
                  "trackingBranchName":tracking.trim()}))
    }

    fn execute(&self, input: &Value) -> Result<Value> {
        let field = |key: &str| input[key].as_str().ok_or_else(|| format!("Invalid Git field: {key}"));
        match field("op")? {
            "status" => return self.status(),
            "fileDiff" => return self.file_diff(field("path")?, input["staged"] == true),
            "stage" => self.run(&["add", "-A", "--", field("path")?])?,
            "unstage" => self.run(&["reset", "-q", "--", field("path")?])?,
            "commit" => self.run(&["commit", "-m", field("message")?])?,
            "create" => self.run(&["switch", "--no-guess", "-c", field("branch")?])?,
            "switch" => self.run(&["switch", "--no-guess", "--", field("branch")?])?,
            "push" => return self.push(),
            _ => return Err("Unknown Git operation".into()),
        };
        Ok(json!({}))
    }
}

// Git doesn't include new files in --numstat. Count small text files only,
// without following a symlink or reading a pipe in a project.
fn new_lines(path: &Path) -> io::Result<usize> {
    const MAX: u64 = 1024 * 1024;
    if !path.components().all(|component| matches!(component, Component::Normal(_))) {
        return Ok(0);
    }
    let info = path.symlink_metadata()?;
    if !info.is_file() || info.len() > MAX {
        return Ok(0);
    }
    let mut data = Vec::with_capacity(info.len() as usize);
    std::fs::File::open(path)?.take(MAX + 1).read_to_end(&mut data)?;
    if data.len() as u64 > MAX || data.contains(&0) || data.is_empty() {
        return Ok(0);
    }
    Ok(data.iter().filter(|&&c| c == b'\n').count() + usize::from(data.last() != Some(&b'\n')))
}

#[derive(Default)]
struct Snapshot<'a> {
    branch: &'a str,
    tracking: &'a str,
    oid: &'a str,
    ahead: usize,
    behind: usize,
    index: Vec<Value>,
    work: Vec<Value>,
}

impl<'a> Snapshot<'a> {
    // Paths from status v2 are relative to the repository; numstat --relative
    // uses the project. With -z, renamed files carry the old name separately.
    fn parse(status: &'a str, prefix: &str) -> Result<Self> {
        let mut result = Self::default();
        let mut lines = status.split_terminator('\0');
        while let Some(line) = lines.next() {
            if let Some(head) = line.strip_prefix("# branch.head ") {
                if head != "(detached)" {
                    result.branch = head;
                }
            } else if let Some(oid) = line.strip_prefix("# branch.oid ") {
                result.oid = oid;
            } else if let Some(upstream) = line.strip_prefix("# branch.upstream ") {
                result.tracking = upstream;
            } else if let Some(counts) = line.strip_prefix("# branch.ab ") {
                if let Some((a,b)) = counts.split_once(' ') {
                    result.ahead = a.trim_start_matches('+').parse().unwrap_or(0);
                    result.behind = b.trim_start_matches('-').parse().unwrap_or(0);
                }
            } else if let Some(path) = line.strip_prefix("? ") {
                if let Some(name) = path.strip_prefix(prefix) {
                    result.work.push(change(name, "??", false, false));
                }
            } else if let Some(kind @ ("1" | "2" | "u")) = line.split_whitespace().next() {
                let count = match kind { "1" => 9, "2" => 10, _ => 11 };
                let fields: Vec<_> = line.splitn(count, ' ').collect();
                if fields.len() != count || fields[1].len() != 2 || !fields[1].is_ascii() {
                    return Err("Invalid Git status record".into());
                }
                if kind == "2" {
                    lines.next().ok_or("Missing Git rename source")?;
                }
                let Some(name) = fields[count - 1].strip_prefix(prefix) else { continue };
                let xy = fields[1];
                if kind != "u" && !xy.starts_with('.') {
                    result.index.push(change(name, xy, true, false));
                }
                if kind == "u" || !xy.ends_with('.') {
                    let mut row = change(name, xy, false, kind == "u");
                    if kind != "u" && xy.ends_with('M') && fields[4] == fields[5] && fields[4].starts_with("100") {
                        row["indexOid"] = json!(fields[7]);
                    }
                    result.work.push(row);
                }
            }
        }
        Ok(result)
    }
}

fn change(path: &str, xy: &str, staged: bool, conflict: bool) -> Value {
    let xy = xy.replace('.', " ");
    json!({"workspaceRelativePath":path, "x":&xy[..1], "y":&xy[1..], "isStaged":staged,
           "isConflicted":conflict,"isUntracked":xy=="??", "added":0, "removed":0})
}

fn apply_stats(rows: &mut [Value], stats: &str) {
    let mut numbers = HashMap::new();
    let mut fields = stats.split_terminator('\0');
    while let Some(line) = fields.next() {
        let mut parts = line.splitn(3, '\t');
        let (Some(add), Some(del), Some(name)) = (parts.next(), parts.next(), parts.next()) else { continue };
        let name = if name.is_empty() {
            // The -z form of a rename is counts, old name, new name.
            let Some(new_name) = fields.nth(1) else { break };
            new_name
        } else { name };
        numbers.insert(name, (add.parse::<u64>().unwrap_or(0), del.parse::<u64>().unwrap_or(0)));
    }
    for row in rows {
        if let Some((add, del)) = row["workspaceRelativePath"].as_str().and_then(|name| numbers.get(name)) {
            row["added"] = json!(add);
            row["removed"] = json!(del);
        }
    }
}

fn request() -> Result<Value> {
    let mut args = std::env::args_os().skip(1);
    let binary = args.next().ok_or("Missing Git executable")?;
    if !std::path::Path::new(&binary).is_absolute() {
        return Err("Expected absolute Git executable".into());
    }
    let git = Git { binary, prefix: args.collect() };
    let mut text = String::new();
    io::stdin().take(LIMIT as u64).read_to_string(&mut text).map_err(|e| e.to_string())?;
    let input = serde_json::from_str(&text).map_err(|e| e.to_string())?;
    git.execute(&input)
}

fn main() {
    match request() {
        Ok(data) => println!("{data}"),
        Err(message) => println!("{}", json!({"error":message})),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn project_paths_renames_and_conflicts() {
        let status = "# branch.head main\0# branch.ab +2 -3\02 RM N... 100644 100644 100644 a b R100 cf/new file\0cf/old\0u UU N... 100644 100644 100644 100644 a b c cf/c\0? other/file\0? cf/a\tb\0";
        let mut data = Snapshot::parse(status, "cf/").unwrap();
        assert_eq!((data.branch, data.ahead, data.behind), ("main", 2, 3));
        assert_eq!(data.index.len(), 1);
        assert_eq!(data.work.len(), 3);
        assert_eq!(data.work[0]["workspaceRelativePath"], "new file");
        assert_eq!(data.work[1]["isConflicted"], true);
        assert_eq!(data.work[2]["workspaceRelativePath"], "a\tb");
        apply_stats(&mut data.index, "2\t1\t\0old\0new file\0");
        assert_eq!(data.index[0]["added"], 2);
        assert_eq!(data.index[0]["removed"], 1);
    }
}
