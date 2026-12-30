//! Optional configuration export tool, shared by all IDE versions using this release.
use crate::{
    areas::{checked, existing},
    download::{aside, check, last_stage, progress, receive},
    github, proxy, try_lock,
};
use anyhow::{ensure, Context, Result};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    env::consts::{ARCH, EXE_SUFFIX, OS},
    fs::{self, File},
    io::{self, Read, Seek, Write},
    path::{Path, PathBuf},
};
use zip::ZipArchive;

const MANIFEST: &str = include_str!("../../../ZCode/packages/desktop/one-c/ibcmd_rs.json");
const MAX_ARCHIVE: u64 = 256 << 20;

struct Tool {
    folder: PathBuf,
    version: String,
    name: String,
    program: String,
    digest: String,
    notices: Vec<String>,
}

impl Tool {
    fn new(home: &Path) -> Option<Self> {
        let target = match (OS, ARCH) {
            ("windows", "x86_64") => "win-x64",
            ("linux", "x86_64") => "linux-x64",
            ("macos", "aarch64") => "mac-arm64",
            _ => return None,
        };
        let release: Value = serde_json::from_str(MANIFEST).expect("ibcmd_rs.json");
        let version = release["version"].as_str()?;
        let asset = &release["assets"][target];
        let triple = asset["triple"].as_str()?;
        Some(Self {
            folder: home.join("tools/ibcmd-rs").join(format!("v{version}")).join(target),
            version: version.to_owned(),
            name: format!("ibcmd-rs-{version}-{triple}"),
            program: format!("ibcmd-rs{EXE_SUFFIX}"),
            digest: asset["sha256"].as_str()?.to_owned(),
            notices: serde_json::from_value(release["notices"].clone()).ok()?,
        })
    }

    fn installed(&self) -> Result<bool> {
        if !checked(&self.folder)?.try_exists()? {
            return Ok(false);
        }
        let exe = checked(&self.folder.join(&self.program))?;
        Ok(exe.try_exists()? && exe.is_file() && exe.metadata()?.len() > 0)
    }

    fn publish(&self, mut file: File, report: &dyn Fn(Value)) -> Result<()> {
        report(progress(tr!("Проверка SHA-256"), 0, 0));
        file.rewind()?;
        let mut hash = Sha256::new();
        io::copy(&mut file, &mut hash)?;
        ensure!(format!("{:x}", hash.finalize()) == self.digest,
                tr!("SHA-256 файла не совпадает с официальным выпуском."));
        file.rewind()?;
        let mut zip = ZipArchive::new(file)?;
        ensure!(!zip.has_duplicate_names(), tr!("Недопустимое содержимое пакета."));
        check()?;
        // Publish the complete directory on the profile volume, even for an external workspace.
        let parent = self.folder.parent().context(tr!("Нет папки"))?;
        let stage = tempfile::Builder::new().prefix(".publish-").tempdir_in(parent)?;
        for entry in self.notices.iter().chain([&self.program]) {
            check()?;
            let mut source = zip.by_name(&format!("{}/{}", self.name, entry))?;
            let path = stage.path().join(entry);
            fs::create_dir_all(path.parent().context(tr!("Нет папки"))?)?;
            let mut output = File::create_new(path)?;
            io::copy(&mut source, &mut output)?;
        }
        #[cfg(unix)]
        crate::package::allow_run(&stage.path().join(&self.program))?;
        #[cfg(all(target_os = "macos", not(test)))]
        {
            let path = stage.path().join(&self.program);
            ensure!(std::process::Command::new("/usr/bin/codesign")
                    .args(["--verify", "--strict"]).arg(&path).status()?.success(),
                    tr!("Не удалось проверить подпись ibcmd-rs."));
        }
        check()?;
        report(last_stage(tr!("Установка для всех рабочих областей")));
        if self.installed()? {
            return Ok(());
        }
        if self.folder.try_exists()? {
            // Keep the old directory until the verified replacement is ready on this volume.
            let backup = tempfile::Builder::new().prefix(".damaged-").tempdir_in(parent)?;
            let previous = backup.path().join("previous");
            fs::rename(&self.folder, &previous)?;
            if let Err(error) = fs::rename(stage.path(), &self.folder) {
                if let Err(restore) = fs::rename(&previous, &self.folder) {
                    let _ = backup.keep();
                    return Err(restore.into());
                }
                return Err(error.into());
            }
            let _ = backup.keep();
        } else {
            fs::rename(stage.path(), &self.folder)?;
        }
        Ok(())
    }
}

pub fn status(home: &Path) -> Value {
    let Some(tool) = Tool::new(home) else {
        return json!({"state":"unsupported"});
    };
    let state = match tool.installed() {
        Ok(true) => "installed",
        Ok(false) if !tool.folder.exists() => "missing",
        _ => "damaged",
    };
    json!({"state":state, "version":tool.version})
}

pub fn install(home: &Path, root: Option<&Path>, session: &str, report: &dyn Fn(Value)) -> Result<Value> {
    let tool = Tool::new(home).context(tr!("Нет готовой сборки"))?;
    let parent = checked(tool.folder.parent().context(tr!("Нет папки"))?)?;
    fs::create_dir_all(&parent)?;
    checked(&parent.join("install.lock"))?;
    let _lock = try_lock(&parent, "install.lock")?.context(tr!("Установка ibcmd-rs уже выполняется."))?;
    if tool.installed()? {
        return Ok(status(home));
    }
    let temp = if let Some(root) = root {
        let runtime = checked(&existing(root)?.join(".metadata/BetterTools"))?;
        fs::create_dir_all(&runtime)?;
        match File::create_new(runtime.join(".gitignore")) {
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => (),
            file => file?.write_all(b"*\n")?,
        }
        checked(&runtime.join("tmp"))?
    } else {
        checked(&parent.join("tmp"))?
    };
    fs::create_dir_all(&temp)?;
    let mut file = tempfile::tempfile_in(temp)?;
    let route = proxy::saved_route(home, session)?;
    let url = format!("https://github.com/Untru/ibcmd-rs/releases/download/v{}/{}.zip", tool.version, tool.name);
    report(progress(tr!("Соединение с GitHub"), 0, 0));
    let reply = aside(move || github::open(&url, "application/octet-stream", "60", &route))??;
    let total = reply.total;
    receive(reply.take(MAX_ARCHIVE + 1), |e| e.into(), &mut file, (tr!("Скачивание с GitHub"), total), report)?;
    tool.publish(file, report)?;
    Ok(status(home))
}

#[cfg(test)]
mod tests {
    use super::*;
    use zip::{write::SimpleFileOptions, ZipWriter};

    #[test]
    #[ignore = "requires the official release archive in BT_TEST_IBCMD_ZIP"]
    fn official_release() {
        let archive = File::open(std::env::var_os("BT_TEST_IBCMD_ZIP").unwrap()).unwrap();
        let root = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(root.path()).unwrap();
        let tool = Tool::new(&home).unwrap();
        fs::create_dir_all(tool.folder.parent().unwrap()).unwrap();
        tool.publish(archive, &|_| ()).unwrap();
        assert!(tool.installed().unwrap());
        let version = std::process::Command::new(tool.folder.join(&tool.program))
            .current_dir(&home)
            .arg("--version")
            .output().unwrap();
        assert!(version.status.success());
        assert!(String::from_utf8_lossy(&version.stdout).starts_with(&format!("ibcmd-rs {}", tool.version)));
    }

    #[test]
    fn verify_before_publishing_and_reuse_without_network() {
        let root = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(root.path()).unwrap();
        let Some(mut tool) = Tool::new(&home) else { return };
        fs::create_dir_all(tool.folder.parent().unwrap()).unwrap();
        assert_eq!(status(&home)["state"], "missing");
        let mut writer = ZipWriter::new(tempfile::tempfile().unwrap());
        for entry in tool.notices.iter().chain([&tool.program, &"ignored".to_string()]) {
            writer.start_file(format!("{}/{}", tool.name, entry), SimpleFileOptions::default()).unwrap();
            writer.write_all(entry.as_bytes()).unwrap();
        }
        let mut zip = writer.finish().unwrap();
        assert!(tool.publish(zip.try_clone().unwrap(), &|_| ()).is_err());
        assert!(!tool.folder.exists());
        zip.rewind().unwrap();
        let mut hash = Sha256::new();
        io::copy(&mut zip, &mut hash).unwrap();
        tool.digest = format!("{:x}", hash.finalize());
        fs::create_dir(&tool.folder).unwrap();
        let old = tool.folder.join("existing");
        fs::write(&old, "previous").unwrap();
        assert_eq!(status(&home)["state"], "damaged");
        let digest = std::mem::take(&mut tool.digest);
        assert!(tool.publish(zip.try_clone().unwrap(), &|_| ()).is_err());
        assert!(old.is_file());
        tool.digest = digest;
        tool.publish(zip.try_clone().unwrap(), &|_| ()).unwrap();
        assert!(!old.exists());
        assert_eq!(status(&home)["state"], "installed");
        fs::write(tool.folder.join(&tool.program), b"").unwrap();
        assert_eq!(status(&home)["state"], "damaged");
        tool.publish(zip, &|_| ()).unwrap();
        assert_eq!(install(&home, None, "", &|_| ()).unwrap()["state"], "installed");
        assert!(!tool.folder.join("ignored").exists());
        for entry in tool.notices.iter().chain([&tool.program]) {
            assert_eq!(fs::read_to_string(tool.folder.join(entry)).unwrap(), *entry);
        }
    }
}
