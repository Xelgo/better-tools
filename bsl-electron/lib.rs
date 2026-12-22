//! Entry point for a dedicated Electron child running in Node mode.
use std::ffi::c_void;
use std::thread;

fn serve() -> bool {
    let (connection, io) = lsp_server::Connection::stdio();
    bsl_analyzer::main_loop(connection).is_ok() && io.join().is_ok()
}

// The module is the child's entry point. Only the LSP owns stdin/stdout.
// No JS values are accessed from the Rust thread. Match the upstream CLI's
// stack reservation for deeply nested expressions.
#[no_mangle]
pub extern "C" fn napi_register_module_v1(_env: *mut c_void, exports: *mut c_void) -> *mut c_void {
    let worker = thread::Builder::new()
        .name("bsl-analyzer-main".into())
        .stack_size(64 * 1024 * 1024)
        .spawn(serve);
    if !matches!(worker.map(|handle| handle.join()), Ok(Ok(true))) {
        std::process::exit(1);
    }
    exports
}
