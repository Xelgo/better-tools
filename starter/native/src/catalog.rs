use anyhow::{ensure, Context, Result};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs,
    io::ErrorKind,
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
        tr!("Папка недоступна.\n{path}", { path: p.display() })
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
            let bytes = fs::read(file)?;
            let data = bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&bytes);
            cat.entries = serde_json::from_slice(data)
                .context(tr!("Не удалось прочитать список рабочих областей"))?;
            for row in &cat.entries {
                ensure!(
                    row["name"].is_string()
                        && row["path"]
                            .as_str()
                            .is_some_and(|s| Path::new(s).is_absolute()),
                    tr!("Неверный формат списка рабочих областей.")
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

fn protected(home: &Path, apps: &Value) -> Result<Vec<PathBuf>> {
    let mut found = vec![home.to_owned(), std::env::current_exe()?];
    found.extend(
        [dirs::desktop_dir(), dirs::document_dir(), dirs::home_dir()]
            .into_iter()
            .flatten(),
    );
    found.extend(
        apps["ide"]
            .as_object()
            .into_iter()
            .flat_map(|m| m.values())
            .chain([&apps["starterPath"]])
            .filter_map(|v| v.as_str().map(PathBuf::from)),
    );
    Ok(found)
}

/// The real path of a folder that can be deleted. This function itself deletes nothing.
fn deletable(root: &Path, protected: &[PathBuf]) -> Result<PathBuf> {
    let real = directory(root)?;
    ensure!(
        real.parent().is_some()
            && key(&real) == key(root)
            && !root.is_symlink()
            && !protected
                .iter()
                .any(|p| Path::new(&key(p)).starts_with(key(&real))),
        tr!("Эту папку можно удалить только из списка.")
    );
    Ok(real)
}

/// The folder was deleted. A disk that is not connected has no parent folder either.
fn gone(root: &Path) -> bool {
    root.symlink_metadata()
        .is_err_and(|e| e.kind() == ErrorKind::NotFound)
        && root.parent().is_some_and(Path::is_dir)
}

/// `area` names the file where the IDE keeps the list of projects.
/// If the settings of a deleted folder were busy, the next call finishes the work.
pub fn delete(root: &Path, area: &str, home: &Path, apps: &Value) -> Result<()> {
    let real = if gone(root) {
        None
    } else {
        Some(deletable(root, &protected(home, apps)?)?)
    };
    let index = home.join("workspaces").join(format!("{area}.json"));
    if index.try_exists()? {
        ensure!(
            index.is_file() && key(&dunce::canonicalize(&index)?) == key(&index),
            tr!("Недопустимый путь к индексу.")
        );
    }
    if let Some(real) = real {
        fs::remove_dir_all(real)?;
    }
    if index.try_exists()? {
        fs::remove_file(index)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn link(path: &Path, target: &Path) {
        #[cfg(unix)]
        std::os::unix::fs::symlink(target, path).unwrap();
        #[cfg(windows)]
        {
            let mut command = std::process::Command::new("cmd");
            command.args(["/c", "mklink", "/J"]).args([path, target]);
            assert!(command.output().unwrap().status.success());
        }
    }

    #[test]
    fn first_list_uses_saved_workspaces() {
        let temp = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(temp.path()).unwrap();
        let saved = home.join("workspaces");
        fs::create_dir(&saved).unwrap();
        let area = home.join("Область");
        let project = home.join("Выгрузка");
        let projects = json!([{"path":project}]);
        let old = json!({"projects":projects});
        let current = json!({"workspacePath":area,"projects":projects});
        fs::write(saved.join("old.json"), old.to_string()).unwrap();
        fs::write(saved.join("current.json"), current.to_string()).unwrap();
        let cat = Catalog::load(home.clone()).unwrap();
        assert_eq!(cat.entries.len(), 2);
        for root in [&area, &project] {
            assert_eq!(cat.entries[cat.index(root).unwrap()], entry(root, ""));
        }
        for text in ["[]", "\u{feff}[]"] {
            fs::write(home.join("launcher.json"), text).unwrap();
            assert!(Catalog::load(home.clone()).unwrap().entries.is_empty());
        }
    }

    #[test]
    fn deleting_a_workspace_leaves_the_link_target_intact() {
        let temp = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(temp.path()).unwrap();
        let area = home.join("Область");
        let project = home.join("Выгрузка");
        fs::create_dir(&area).unwrap();
        fs::create_dir(&project).unwrap();
        let file = project.join("Configuration.xml");
        fs::write(&file, "source").unwrap();
        link(&area.join("linked"), &project);
        delete(&area, "key", &home, &Value::Null).unwrap();
        assert!(!area.exists());
        assert_eq!(fs::read_to_string(file).unwrap(), "source");
    }

    /// Only this test names folders outside its own one, so it must not call `delete`.
    #[test]
    fn folders_that_stay() {
        let temp = tempfile::tempdir().unwrap();
        let temp = dunce::canonicalize(temp.path()).unwrap();
        let [area, project, other] =
            ["Область", "Область/Проект", "Область 2"].map(|n| temp.join(n));
        fs::create_dir(&area).unwrap();
        link(&temp.join("area"), &area);
        link(&temp.join("parent"), &temp);
        let disk = temp.ancestors().last().unwrap();
        for root in [disk, &temp.join("area"), &temp.join("parent/Область")] {
            let error = deletable(root, &[]).unwrap_err().to_string();
            assert!(error.contains("только из списка"), "{error}");
        }
        let mut inside = vec![area.clone(), project];
        if cfg!(windows) {
            inside.push(area.to_str().unwrap().to_uppercase().into());
        }
        for path in inside {
            let error = deletable(&area, &[other.clone(), path]).unwrap_err();
            assert!(error.to_string().contains("только из списка"), "{error}");
        }
        assert_eq!(deletable(&area, &[other, temp.clone()]).unwrap(), area);

        let apps = json!({"ide":{"1.0.0":"ide1","2.0.0":"ide2"},"starterPath":"starter"});
        let found = protected(Path::new("profile"), &apps).unwrap();
        let mut want = ["profile", "ide1", "ide2", "starter"]
            .map(PathBuf::from)
            .to_vec();
        want.extend([std::env::current_exe().unwrap(), dirs::home_dir().unwrap()]);
        want.extend(dirs::desktop_dir().into_iter().chain(dirs::document_dir()));
        for path in want {
            assert!(found.contains(&path), "{}", path.display());
        }
    }

    /// Without the checks this would delete only temporary folders.
    #[test]
    fn nothing_is_deleted_after_a_refusal() {
        let temp = tempfile::tempdir().unwrap();
        let temp = dunce::canonicalize(temp.path()).unwrap();
        let [area, profile] = ["Область", "Область/Профиль"].map(|n| temp.join(n));
        let index = profile.join("workspaces/key.json");
        fs::create_dir_all(index.parent().unwrap()).unwrap();
        fs::write(&index, "{}").unwrap();
        link(&temp.join("parent"), &temp);
        let missing = temp.join("Нет/Область");
        for root in [&area, &temp.join("parent/Область/Профиль"), &missing] {
            delete(root, "key", &profile, &Value::Null).unwrap_err();
            assert!(index.is_file(), "{}", root.display());
        }
    }
}
