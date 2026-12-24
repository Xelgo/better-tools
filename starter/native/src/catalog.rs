use anyhow::{bail, ensure, Context, Result};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs,
    path::{Path, PathBuf},
};

pub fn key(p: &Path) -> String {
    let s = p.to_string_lossy();
    if cfg!(windows) {
        s.replace('/', "\\").to_lowercase()
    } else {
        s.into_owned()
    }
}
pub fn hash(p: &Path) -> String {
    format!("{:x}", Sha256::digest(key(p).as_bytes()))
}
pub fn directory(p: &Path) -> Result<PathBuf> {
    ensure!(
        p.is_absolute() && p.is_dir(),
        "Папка недоступна.\n{}",
        p.display()
    );
    Ok(dunce::canonicalize(p)?)
}
pub fn entry(p: &Path, version: &str) -> Value {
    let name = p.file_name().unwrap_or(p.as_os_str());
    json!({"path":p,"name":name.to_string_lossy(),"lastUsed":0,"pinned":false,"ideVersion":version})
}

pub struct Catalog {
    pub home: PathBuf,
    pub entries: Vec<Value>,
}
impl Catalog {
    pub fn load(home: PathBuf) -> Result<Self> {
        let mut cat = Self {
            home,
            entries: vec![],
        };
        let file = cat.home.join("launcher.json");
        if file.try_exists()? {
            cat.entries = serde_json::from_slice(&fs::read(file)?)
                .context("Не удалось прочитать список рабочих областей")?;
            for row in &cat.entries {
                ensure!(
                    row["name"].is_string()
                        && row["path"]
                            .as_str()
                            .is_some_and(|s| Path::new(s).is_absolute()),
                    "Неверный формат списка рабочих областей."
                );
            }
        } else {
            let dir = cat.home.join("workspaces");
            if dir.try_exists()? {
                for file in fs::read_dir(dir)? {
                    let path = file?.path();
                    if !path.extension().is_some_and(|s| s == "json") {
                        continue;
                    }
                    let Ok(data) = serde_json::from_slice::<Value>(&fs::read(path)?) else {
                        continue;
                    };
                    if let Some(s) = data["workspacePath"]
                        .as_str()
                        .or_else(|| data["projects"][0]["path"].as_str())
                    {
                        let p = Path::new(s);
                        if p.is_absolute() && cat.index(p).is_none() {
                            cat.entries.push(entry(p, ""));
                        }
                    }
                }
            }
        }
        Ok(cat)
    }
    pub fn index(&self, p: &Path) -> Option<usize> {
        let wanted = key(p);
        self.entries
            .iter()
            .position(|v| key(Path::new(v["path"].as_str().unwrap())) == wanted)
    }
    pub fn save(&mut self, next: Vec<Value>, before: impl FnOnce() -> Result<()>) -> Result<()> {
        let mut temp = tempfile::NamedTempFile::new_in(&self.home)?;
        serde_json::to_writer_pretty(&mut temp, &next)?;
        temp.as_file().sync_all()?;
        before()?;
        temp.persist(self.home.join("launcher.json"))?;
        self.entries = next;
        Ok(())
    }
    pub fn add(&mut self, root: &Path, version: &str) -> Result<()> {
        if self.index(root).is_none() {
            let mut rows = self.entries.clone();
            rows.insert(0, entry(root, version));
            self.save(rows, || Ok(()))?;
        }
        Ok(())
    }
}

/// `area` names the file where the IDE keeps the list of projects.
pub fn delete(root: &Path, area: &str, home: &Path, apps: &Value) -> Result<()> {
    let real = directory(root)?;
    ensure!(
        real.parent().is_some() && key(&real) == key(root) && !root.is_symlink(),
        "Эту папку можно удалить только из списка."
    );
    let mut protected = vec![home.to_owned(), std::env::current_exe()?];
    protected.extend(
        [dirs::desktop_dir(), dirs::document_dir(), dirs::home_dir()]
            .into_iter()
            .flatten(),
    );
    protected.extend(
        apps["ide"]
            .as_object()
            .into_iter()
            .flat_map(|m| m.values())
            .chain([&apps["starterPath"]])
            .filter_map(|v| v.as_str().map(PathBuf::from)),
    );
    if protected
        .iter()
        .any(|p| Path::new(&key(p)).starts_with(key(&real)))
    {
        bail!("Эту папку можно удалить только из списка.");
    }
    let index = home.join("workspaces").join(format!("{area}.json"));
    if index.try_exists()? {
        ensure!(
            index.is_file() && key(&dunce::canonicalize(&index)?) == key(&index),
            "Недопустимый путь к индексу."
        );
    }
    fs::remove_dir_all(&real)?;
    if index.try_exists()? {
        fs::remove_file(index)?;
    }
    Ok(())
}
