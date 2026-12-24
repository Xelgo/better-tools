#[cfg(windows)]
#[path = "../../packaging/windows.rs"]
mod windows;

fn main() {
    println!("cargo:rerun-if-env-changed=BT_VERSION");
    let version = std::env::var("BT_VERSION").unwrap_or_else(|_| env!("CARGO_PKG_VERSION").into());
    println!("cargo:rustc-env=BT_VERSION={version}");
    #[cfg(windows)]
    {
        let icon = "../../ZCode/packages/desktop/one-c/web/brand/better-tools.ico";
        let name = "Better Tools Starter";
        windows::describe("../..", &format!("{name}.exe"), name, name, &version, Some(icon));
    }
}
