fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    // The interpreter provides the Python symbols when it loads the extension.
    // Only the macOS linker needs permission to leave them unresolved.
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("macos") {
        println!("cargo:rustc-cdylib-link-arg=-undefined");
        println!("cargo:rustc-cdylib-link-arg=dynamic_lookup");
    }
}
