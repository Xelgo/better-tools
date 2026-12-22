fn main() {
    println!("cargo:rerun-if-env-changed=BT_VERSION");
    let version = std::env::var("BT_VERSION").unwrap_or_else(|_| env!("CARGO_PKG_VERSION").into());
    println!("cargo:rustc-env=BT_VERSION={version}");
    #[cfg(windows)]
    {
        let icon = "../../ZCode/packages/desktop/one-c/web/brand/better-tools.ico";
        println!("cargo:rerun-if-changed={icon}");
        let mut res = winresource::WindowsResource::new();
        res.set_icon(icon)
            .set("ProductName", "Better Tools Starter")
            .set("FileDescription", "Better Tools Starter")
            .set("ProductVersion", &version)
            .set("FileVersion", &version);
        if std::env::var("CARGO_CFG_TARGET_ENV").as_deref() == Ok("gnu") {
            res.set_windres_path("windres").set_ar_path("ar");
        }
        res.compile().expect("Windows resources");
    }
}
