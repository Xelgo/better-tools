#[cfg(windows)]
#[path = "../../packaging/windows.rs"]
mod windows;

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    println!("cargo:rerun-if-env-changed=BT_VERSION");
    println!("cargo:rerun-if-env-changed=BT_BUILD_IDE");
    #[cfg(windows)]
    {
        let version = std::env::var("BT_VERSION").unwrap_or_else(|_| env!("CARGO_PKG_VERSION").into());
        let icon = "../../ide/packages/desktop/one-c/web/brand/better-tools.ico";
        let name = if std::env::var("BT_BUILD_IDE").as_deref() == Ok("1") {
            "Better Tools IDE"
        } else {
            "Better Tools Starter"
        };
        windows::describe("../..", &format!("{name}.exe"), name, name, &version, Some(icon));
    }
}
