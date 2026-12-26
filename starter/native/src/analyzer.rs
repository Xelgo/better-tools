//! BSL Analyzer for all workspaces: the same release, places and texts as in bsl_install.py, which the IDE runs.
use crate::{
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
    path::{Path, PathBuf},
    time::Duration,
};
use tempfile::NamedTempFile;

const RUNTIME: &str = ".metadata/BetterTools";
const PREFIX: &str = "bsl-install-";
/// The starter keeps this file in its temporary folder locked while it works.
const OWNER: &str = "starter.lock";
const DAY: Duration = Duration::from_secs(24 * 60 * 60);

/// The version, sizes and SHA-256. The IDE reads the same file.
fn release() -> Value {
    let text = include_str!("../../../ZCode/packages/desktop/one-c/bsl_analyzer.json");
    // Tests have a file of their own. A released program does not contain this line.
    #[cfg(debug_assertions)]
    let text = &env::var("BT_TEST_ANALYZER").unwrap_or(text.into());
    serde_json::from_str(text).expect("bsl_analyzer.json")
}

/// Windows on ARM tells a program for x64 that the processor is x64 too.
#[cfg(windows)]
fn processor() -> Option<String> {
    use crate::winhttp::wide;
    use windows_sys::Win32::System::Registry::*;
    let key = wide(r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment");
    let name = wide("PROCESSOR_ARCHITECTURE");
    let mut data = [0u16; 64];
    let mut size = size_of_val(&data) as u32;
    // The system writes no more than `size` bytes.
    let status = unsafe {
        RegGetValueW(
            HKEY_LOCAL_MACHINE, key.as_ptr(), name.as_ptr(), RRF_RT_REG_SZ,
            std::ptr::null_mut(), data.as_mut_ptr().cast(), &mut size,
        )
    };
    let end = data.iter().position(|c| *c == 0)?;
    (status == 0).then(|| String::from_utf16_lossy(&data[..end]))
}

/// The IDE takes the build for the processor, and Windows on ARM also runs this program for x64.
fn cpu() -> String {
    #[cfg(windows)]
    if let Some(name) = processor() {
        return name.to_lowercase();
    }
    match ARCH {
        "x86_64" => "amd64",
        "aarch64" => "arm64",
        other => other,
    }
    .into()
}

/// "Из папки…" of the starter does not install the analyzer.
fn failed(error: Error) -> Error {
    let text = format!("{error:#}").replace(
        tr!("выберите \"Из папки…\""),
        tr!("нажмите в IDE \"Выбрать офлайн-архив\""),
    );
    anyhow!(tr!("Не удалось скачать BSL Analyzer с GitHub. {text}", { text: text }))
}

/// Deletes what killed installations have left. Profiles have separate locks but can share a workspace,
/// so a folder of a starter must be without its owner. The IDE marks nothing: its folder must be older than `age`.
fn clean(temp: &Path, age: Duration) {
    for item in fs::read_dir(temp).into_iter().flatten().flatten() {
        let folder = item.path();
        let name = item.file_name();
        if !name.to_str().is_some_and(|name| name.starts_with(PREFIX))
            || !item.file_type().is_ok_and(|kind| kind.is_dir())
        {
            continue;
        }
        let dead = if folder.join(OWNER).is_file() {
            matches!(try_lock(&folder, OWNER), Ok(Some(_)))
        } else {
            let changed = item.metadata().and_then(|data| data.modified());
            changed.is_ok_and(|time| time.elapsed().is_ok_and(|passed| passed > age))
        };
        if dead {
            let _ = fs::remove_dir_all(folder);
        }
    }
}

struct Analyzer {
    home: PathBuf,
    runtime: Option<PathBuf>,
    version: String,
    target: String,
    name: String,
    /// 0 if there is no build for this system.
    size: u64,
    digest: String,
    path: PathBuf,
}

impl Analyzer {
    fn new(home: &Path, root: Option<&Path>) -> Result<Self> {
        let release = release();
        let version = release["version"].as_str().unwrap_or("").to_owned();
        let system = if cfg!(target_os = "macos") {
            "darwin"
        } else {
            env::consts::OS
        };
        let target = format!("{system}-{}", cpu());
        let asset = &release["assets"][&target];
        let mut analyzer = Self {
            home: home.into(),
            runtime: root
                .map(|path| checked(&areas::existing(path)?.join(RUNTIME)))
                .transpose()?,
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
            tr!("Проверка SHA-256 не пройдена. Размер файла не совпадает с выпуском.")
        );
        let mut hash = Sha256::new();
        File::open(&file)
            .and_then(|mut source| io::copy(&mut source, &mut hash))
            .with_context(|| tr!("Не удалось прочитать \"{path}\"", { path: file.display() }))?;
        ensure!(
            format!("{:x}", hash.finalize()) == self.digest,
            tr!("SHA-256 файла не совпадает с официальным выпуском.")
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
                    tr!("Нельзя изменить права файла с несколькими жёсткими ссылками.")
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
        self.runtime
            .iter()
            .cloned()
            .chain(known)
            .map(|folder| self.place(&folder))
            .find(|file| self.verify(file).is_ok())
    }

    /// Does not hash the installed file: the window asks every time it opens.
    fn state(&self) -> Result<&'static str> {
        let lock = checked(&self.path.parent().context(tr!("Нет папки"))?.with_extension("lock"))?;
        if let Ok(file) = File::open(lock) {
            if matches!(file.try_lock_shared(), Err(fs::TryLockError::WouldBlock)) {
                return Ok("running");
            }
        }
        if !checked(&self.path)?.try_exists()? {
            let found = self.previous().is_some();
            return Ok(if found { "installed" } else { "missing" });
        }
        let data = fs::metadata(&self.path)?;
        ensure!(
            data.is_file() && data.len() == self.size,
            tr!("Размер файла не совпадает с выпуском. Переместите файл из папки установки и повторите попытку.")
        );
        Ok("installed")
    }

    fn status(&self) -> Value {
        let set = |name| env::var_os(name).is_some_and(|value| !value.is_empty());
        let (state, message) = if set("ONEC_NO_LSP") {
            let text = tr!("Анализатор отключён переменной ONEC_NO_LSP.");
            ("disabled", text.into())
        } else if set("ONEC_BSL_ANALYZER") {
            let text = tr!("Файл анализатора задан переменной ONEC_BSL_ANALYZER.");
            ("override", text.into())
        } else if self.size == 0 {
            let version = &self.version;
            let text = tr!("Для этой системы нет готовой сборки BSL Analyzer {version}.", { version: version });
            ("unsupported", text)
        } else {
            match self.state() {
                Ok("running") => ("running", tr!("Установка BSL Analyzer уже выполняется.").into()),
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
            anyhow!(tr!("{error} Переместите файл из папки установки и повторите попытку.", { error: format!("{e:#}") }))
        })?;
        Ok(true)
    }

    /// A copy gets the rights of the profile, a link would keep the ones of the workspace.
    /// Never replaces a file: the IDE could publish its own copy first, and the caller checks that one.
    fn publish_copy(&self, file: &Path) -> Result<()> {
        let folder = self.path.parent().context(tr!("Нет папки"))?;
        let failed = || tr!("Не удалось записать \"{path}\"", { path: self.path.display() });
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
        let route = proxy::saved_route(&self.home, session)?;
        // Before the first workspace only the shared installation folder exists.
        let folder = self.path.ancestors().nth(2).context(tr!("Нет папки"))?;
        let shared = checked(&folder.join("tmp"))?;
        clean(&shared, DAY);
        let temp = match &self.runtime {
            Some(runtime) => checked(&runtime.join("tmp"))?,
            None => shared,
        };
        clean(&temp, DAY);
        let place = fs::create_dir_all(&temp).and_then(|()| {
            let mut folder = tempfile::Builder::new();
            folder.prefix(PREFIX).tempdir_in(&temp)
        });
        let place = place.with_context(|| tr!("Не удалось создать временную папку в \"{path}\"", { path: temp.display() }))?;
        // Some network disks have no locks. Then nobody deletes this folder.
        let _owner = try_lock(place.path(), OWNER);
        let stage = place.path().join(&self.name);
        let url = format!(
            "https://github.com/itrous/bsl-analyzer/releases/download/v{}/{}",
            self.version, self.name
        );
        report(progress(tr!("Соединение с GitHub"), 0, 0));
        let reply = aside(move || github::open(&url, "application/octet-stream", "45", &route))?;
        let reply = reply.map_err(failed)?;
        let target = File::create_new(&stage).with_context(|| tr!("Не удалось записать \"{path}\"", { path: stage.display() }))?;
        receive(
            // One extra byte is enough to fail the check.
            reply.take(self.size + 1),
            |e| failed(e.into()),
            target,
            (tr!("Скачивание с GitHub"), self.size),
            report,
        )?;
        report(progress(tr!("Проверка SHA-256"), 0, 0));
        self.verify_program(&stage)?;
        check()?;
        report(last_stage(tr!("Установка для всех рабочих областей")));
        self.publish_copy(&stage)?;
        self.verify_program(&self.path)
    }

    fn install(&self, session: &str, report: &dyn Fn(Value)) -> Result<()> {
        if let Some(runtime) = &self.runtime {
            fs::create_dir_all(runtime)
                .with_context(|| tr!("Не удалось создать папку \"{path}\"", { path: runtime.display() }))?;
            // Git must not see our files even in a repository without its own .gitignore.
            match File::create_new(runtime.join(".gitignore")) {
                Err(e) if e.kind() == ErrorKind::AlreadyExists => (),
                file => file?.write_all(b"*\n")?,
            }
        }
        let folder = self.path.ancestors().nth(2).context(tr!("Нет папки"))?;
        let lock = format!("{}.lock", self.target);
        checked(&folder.join(&lock))?;
        fs::create_dir_all(folder).with_context(|| tr!("Не удалось создать папку \"{path}\"", { path: folder.display() }))?;
        let _lock = try_lock(folder, &lock)?.context(tr!("Установка BSL Analyzer уже выполняется."))?;
        if !self.installed()? {
            self.download(session, report)?;
        }
        Ok(())
    }
}

/// Only reads.
pub fn status(home: &Path, root: Option<&Path>) -> Result<Value> {
    Ok(Analyzer::new(home, root)?.status())
}

pub fn install(
    home: &Path,
    root: Option<&Path>,
    session: &str,
    report: &dyn Fn(Value),
) -> Result<Value> {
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
        let mut analyzer = Analyzer::new(&home, Some(&home)).unwrap();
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

    #[test]
    fn only_dead_installations_are_cleaned() {
        let folder = tempfile::tempdir().unwrap();
        let temp = folder.path();
        let names = [
            "bsl-install-dead",
            "bsl-install-live",
            "bsl-install-ide",
            "bt-build-1",
        ];
        for name in names {
            fs::create_dir(temp.join(name)).unwrap();
            fs::write(temp.join(name).join("part"), "part").unwrap();
        }
        fs::write(temp.join(names[0]).join(OWNER), "").unwrap();
        let live = try_lock(&temp.join(names[1]), OWNER).unwrap().unwrap();
        let left = || names.map(|name| temp.join(name).join("part").is_file());
        clean(temp, DAY);
        assert_eq!(left(), [false, true, true, true]);
        std::thread::sleep(Duration::from_millis(50));
        clean(temp, Duration::ZERO);
        assert_eq!(left(), [false, true, false, true]);
        drop(live);
        clean(temp, DAY);
        assert_eq!(left(), [false, false, false, true]);
    }

    #[test]
    fn advice_is_about_the_analyzer() {
        let text = failed(crate::curl::failure(6, "", true)).to_string();
        assert!(
            text.contains("нажмите в IDE") && !text.contains("Из папки"),
            "{text}"
        );
    }
}
