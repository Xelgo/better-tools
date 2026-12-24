//! BSL Analyzer for all workspaces: the same release, places and texts as in bsl_install.py, which the IDE runs.
use crate::{
    apps::at,
    areas::{self, checked},
    catalog::Catalog,
    download::{aside, check, last_stage, progress, receive},
    github, proxy, try_lock,
};
use anyhow::{anyhow, ensure, Context, Error, Result};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    env::{
        self,
        consts::{ARCH, EXE_SUFFIX},
    },
    fs::{self, File},
    io::{self, ErrorKind, Read, Write},
    iter,
    path::{Path, PathBuf},
};
use tempfile::NamedTempFile;

const RUNTIME: &str = ".metadata/BetterTools";

/// The version, sizes and SHA-256. The IDE reads the same file.
fn release() -> Value {
    let text = include_str!("../../../ZCode/packages/desktop/one-c/bsl_analyzer.json");
    // Tests have a file of their own. A released program does not contain this line.
    #[cfg(debug_assertions)]
    let text = &env::var("BT_TEST_ANALYZER").unwrap_or(text.into());
    serde_json::from_str(text).expect("bsl_analyzer.json")
}

struct Analyzer {
    home: PathBuf,
    runtime: PathBuf,
    version: String,
    target: String,
    name: String,
    /// 0 if there is no build for this system.
    size: u64,
    digest: String,
    path: PathBuf,
}

impl Analyzer {
    fn new(home: &Path, root: &Path) -> Result<Self> {
        let release = release();
        let version = release["version"].as_str().unwrap_or("").to_owned();
        let system = if cfg!(target_os = "macos") {
            "darwin"
        } else {
            env::consts::OS
        };
        let cpu = match ARCH {
            "x86_64" => "amd64",
            "aarch64" => "arm64",
            other => other,
        };
        let target = format!("{system}-{cpu}");
        let asset = &release["assets"][&target];
        let mut analyzer = Self {
            home: home.into(),
            runtime: checked(&areas::existing(root)?.join(RUNTIME))?,
            name: format!("bsl-analyzer-app-{target}{EXE_SUFFIX}"),
            size: asset["size"].as_u64().unwrap_or(0),
            digest: asset["sha256"].as_str().unwrap_or("").into(),
            path: PathBuf::new(),
            version,
            target,
        };
        analyzer.path = analyzer.place(home);
        Ok(analyzer)
    }

    fn place(&self, folder: &Path) -> PathBuf {
        let version = format!("v{}", self.version);
        let mut path = folder.to_owned();
        path.extend(["tools", "bsl-analyzer", "upstream"]);
        path.extend([&version, &self.target, &self.name]);
        path
    }

    fn verify(&self, file: &Path) -> Result<()> {
        let file = checked(file)?;
        let data = fs::metadata(&file).ok();
        ensure!(
            data.is_some_and(|d| d.is_file() && d.len() == self.size),
            "Проверка SHA-256 не пройдена. Размер файла не совпадает с выпуском."
        );
        let mut hash = Sha256::new();
        File::open(&file)
            .and_then(|mut source| io::copy(&mut source, &mut hash))
            .with_context(|| at("Не удалось прочитать", &file))?;
        ensure!(
            format!("{:x}", hash.finalize()) == self.digest,
            "SHA-256 файла не совпадает с официальным выпуском."
        );
        Ok(())
    }

    /// The file is right and the IDE can run it.
    fn verify_program(&self, file: &Path) -> Result<()> {
        self.verify(file)?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::MetadataExt;
            let data = fs::metadata(file)?;
            if data.mode() & 0o100 == 0 {
                ensure!(
                    data.nlink() == 1,
                    "Нельзя изменить права файла с несколькими жёсткими ссылками."
                );
                crate::package::allow_run(file)?;
            }
        }
        Ok(())
    }

    /// Older versions kept the file in a workspace. It stays there for them.
    fn previous(&self) -> Option<PathBuf> {
        let areas = Catalog::load(self.home.clone()).map_or(vec![], |catalog| catalog.entries);
        let known = areas
            .iter()
            .filter_map(|row| checked(&Path::new(row["path"].as_str()?).join(RUNTIME)).ok());
        iter::once(self.runtime.clone())
            .chain(known)
            .map(|folder| self.place(&folder))
            .find(|file| self.verify(file).is_ok())
    }

    /// Does not hash the installed file: the window asks every time it opens.
    fn state(&self) -> Result<&'static str> {
        if !checked(&self.path)?.try_exists()? {
            let found = self.previous().is_some();
            return Ok(if found { "installed" } else { "missing" });
        }
        let data = fs::metadata(&self.path)?;
        ensure!(
            data.is_file() && data.len() == self.size,
            "Размер файла не совпадает с выпуском. Переместите файл из папки установки и повторите попытку."
        );
        Ok("installed")
    }

    fn status(&self) -> Value {
        let set = |name| env::var_os(name).is_some_and(|value| !value.is_empty());
        let (state, message) = if set("ONEC_NO_LSP") {
            let text = "Анализатор отключён переменной ONEC_NO_LSP.";
            ("disabled", text.into())
        } else if set("ONEC_BSL_ANALYZER") {
            let text = "Файл анализатора задан переменной ONEC_BSL_ANALYZER.";
            ("override", text.into())
        } else if self.size == 0 {
            let version = &self.version;
            let text = format!("Для этой системы нет готовой сборки BSL Analyzer {version}.");
            ("unsupported", text)
        } else {
            match self.state() {
                Ok(state) => (state, String::new()),
                Err(e) => ("damaged", format!("{e:#}\n{}", self.path.display())),
            }
        };
        json!({"state":state,"message":message,"version":self.version,"size":self.size})
    }

    fn installed(&self) -> Result<bool> {
        if !checked(&self.path)?.try_exists()? {
            let Some(file) = self.previous() else {
                return Ok(false);
            };
            self.publish_copy(&file)?;
        }
        self.verify_program(&self.path).map_err(|e| {
            anyhow!("{e:#} Переместите файл из папки установки и повторите попытку.")
        })?;
        Ok(true)
    }

    /// Never replaces a file: the IDE could publish its own copy first, and the caller checks that one.
    fn publish_copy(&self, file: &Path) -> Result<()> {
        let folder = self.path.parent().context("Нет папки")?;
        let failed = || at("Не удалось записать", &self.path);
        fs::create_dir_all(folder).with_context(failed)?;
        let mut copy = NamedTempFile::new_in(folder).with_context(failed)?;
        io::copy(&mut File::open(file)?, &mut copy).with_context(failed)?;
        let copy = copy.into_temp_path();
        self.verify_program(&copy)?;
        match copy.persist_noclobber(&self.path) {
            Err(e) if e.error.kind() != ErrorKind::AlreadyExists => {
                Err(e.error).with_context(failed)
            }
            _ => Ok(()),
        }
    }

    fn download(&self, session: &str, report: &dyn Fn(Value)) -> Result<()> {
        let failed = |e: Error| anyhow!("Не удалось скачать BSL Analyzer с GitHub. {e:#}");
        let route = proxy::saved_route(&self.home, session)?;
        let temp = checked(&self.runtime.join("tmp"))?;
        let place = fs::create_dir_all(&temp).and_then(|()| {
            let mut folder = tempfile::Builder::new();
            folder.prefix("bsl-install-").tempdir_in(&temp)
        });
        let place = place.with_context(|| at("Не удалось создать временную папку в", &temp))?;
        let stage = place.path().join(&self.name);
        let url = format!(
            "https://github.com/itrous/bsl-analyzer/releases/download/v{}/{}",
            self.version, self.name
        );
        report(progress("Соединение с GitHub", 0, 0));
        let reply = aside(move || github::open(&url, "application/octet-stream", "45", &route))?;
        let reply = reply.map_err(failed)?;
        let target = File::create_new(&stage).with_context(|| at("Не удалось записать", &stage))?;
        receive(
            // One extra byte is enough to fail the check.
            reply.take(self.size + 1),
            |e| failed(e.into()),
            target,
            ("Скачивание с GitHub", self.size),
            report,
        )?;
        report(progress("Проверка SHA-256", 0, 0));
        self.verify_program(&stage)?;
        check()?;
        report(last_stage("Установка для всех рабочих областей"));
        let folder = self.path.parent().context("Нет папки")?;
        fs::create_dir_all(folder).with_context(|| at("Не удалось создать папку", folder))?;
        if fs::hard_link(&stage, &self.path).is_err() {
            // The profile is on another disk, or its disk has no hard links.
            self.publish_copy(&stage)?;
        }
        self.verify_program(&self.path)
    }

    fn install(&self, session: &str, report: &dyn Fn(Value)) -> Result<()> {
        fs::create_dir_all(&self.runtime)
            .with_context(|| at("Не удалось создать папку", &self.runtime))?;
        // Git must not see our files even in a repository without its own .gitignore.
        match File::create_new(self.runtime.join(".gitignore")) {
            Err(e) if e.kind() == ErrorKind::AlreadyExists => (),
            file => file?.write_all(b"*\n")?,
        }
        let folder = self.path.ancestors().nth(2).context("Нет папки")?;
        let lock = format!("{}.lock", self.target);
        checked(&folder.join(&lock))?;
        fs::create_dir_all(folder).with_context(|| at("Не удалось создать папку", folder))?;
        let _lock = try_lock(folder, &lock)?.context("Установка BSL Analyzer уже выполняется.")?;
        if !self.installed()? {
            self.download(session, report)?;
        }
        Ok(())
    }
}

/// Only reads.
pub fn status(home: &Path, root: &Path) -> Result<Value> {
    Ok(Analyzer::new(home, root)?.status())
}

/// The workspace `root` holds only the temporary files.
pub fn install(home: &Path, root: &Path, session: &str, report: &dyn Fn(Value)) -> Result<Value> {
    let analyzer = Analyzer::new(home, root)?;
    let status = analyzer.status();
    ensure!(
        matches!(
            status["state"].as_str(),
            Some("installed" | "missing" | "damaged")
        ),
        "{}",
        status["message"].as_str().unwrap_or("")
    );
    analyzer.install(session, report)?;
    Ok(analyzer.status())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn copy_never_replaces_a_file() {
        let folder = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(folder.path()).unwrap();
        let mut analyzer = Analyzer::new(&home, &home).unwrap();
        let source = home.join("source");
        fs::write(&source, "program").unwrap();
        analyzer.size = 7;
        assert!(analyzer.publish_copy(&source).is_err());
        let target = analyzer.path.parent().unwrap().to_owned();
        let files = || fs::read_dir(&target).unwrap().count();
        assert_eq!(files(), 0);
        analyzer.digest = format!("{:x}", Sha256::digest("program"));
        analyzer.publish_copy(&source).unwrap();
        analyzer.verify_program(&analyzer.path).unwrap();
        fs::write(&analyzer.path, "other").unwrap();
        analyzer.publish_copy(&source).unwrap();
        assert_eq!(fs::read(&analyzer.path).unwrap(), b"other");
        assert_eq!(files(), 1);
    }
}
