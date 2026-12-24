//! File information, manifest and icon of a Windows program. The build scripts of both crates include this file.
//! `root` is the way from the crate to the repository.
use std::env;
use winresource::{VersionInfo, WindowsResource};

pub fn describe(root: &str, file: &str, product: &str, description: &str, version: &str, icon: Option<&str>) {
    let manifest = format!("{root}/packaging/windows.manifest");
    println!("cargo:rerun-if-changed={root}/packaging/windows.rs");
    println!("cargo:rerun-if-changed={manifest}");
    // 1.2.3 becomes 1.2.3.0, sixteen bits for each number.
    let number = version.split('.').fold(0, |all, part| {
        all << 16 | u64::from(part.parse::<u16>().expect("Version X.Y.Z up to 65535"))
    }) << 16;
    let mut res = WindowsResource::new();
    res.set_version_info(VersionInfo::FILEVERSION, number)
        .set_version_info(VersionInfo::PRODUCTVERSION, number)
        .set("FileVersion", version)
        .set("ProductVersion", version)
        .set("CompanyName", "Better Tools")
        .set("ProductName", product)
        .set("FileDescription", description)
        .set("OriginalFilename", file)
        .set("InternalName", file.rsplit_once('.').map_or(file, |(name, _)| name));
    if file.ends_with(".exe") {
        res.set_manifest_file(&manifest);
    }
    if let Some(icon) = icon {
        println!("cargo:rerun-if-changed={icon}");
        res.set_icon(icon);
    }
    if env::var("CARGO_CFG_TARGET_ENV").as_deref() == Ok("gnu") {
        res.set_windres_path("windres").set_ar_path("ar");
    } else {
        // A hash of the content instead of the build time: the same sources give the same file.
        println!("cargo:rustc-link-arg=/Brepro");
    }
    res.compile().expect("Windows resources");
}
