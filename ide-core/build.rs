#[cfg(windows)]
#[path = "../packaging/windows.rs"]
mod windows;

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    // Set by build.py for a package. The library and the program are built separately, each with its own name.
    println!("cargo:rerun-if-env-changed=BT_VERSION");
    println!("cargo:rerun-if-env-changed=BT_FILE");
    #[cfg(windows)]
    if let (Ok(version), Ok(file)) = (std::env::var("BT_VERSION"), std::env::var("BT_FILE")) {
        let description = match file.as_str() {
            "bt_git.exe" => "Git worker",
            "bt_source_watch.exe" => "source watcher",
            _ => "source reader",
        };
        windows::describe("..", &file, "Better Tools IDE", &format!("Better Tools {description}"), &version, None);
    }
    // The interpreter provides the Python symbols when it loads the extension.
    // Only the macOS linker needs permission to leave them unresolved.
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("macos") {
        println!("cargo:rustc-cdylib-link-arg=-undefined");
        println!("cargo:rustc-cdylib-link-arg=dynamic_lookup");
    }
}
