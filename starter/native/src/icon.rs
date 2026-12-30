use anyhow::Result;
use tao::window::Window;

// The macOS bundle supplies its own application icon.
#[cfg(windows)]
pub fn set_icon(win: &Window) -> Result<()> {
    use tao::{
        dpi::PhysicalSize,
        platform::windows::{IconExtWindows, WindowExtWindows},
        window::Icon,
    };

    // winresource embeds the same multi-size ICO as resource 1 in both executables.
    let icon = |logical: f64| {
        let pixels = (logical * win.scale_factor()).round() as u32;
        Icon::from_resource(1, Some(PhysicalSize::new(pixels, pixels)))
    };
    win.set_window_icon(Some(icon(16.)?));
    win.set_taskbar_icon(Some(icon(32.)?));
    Ok(())
}

#[cfg(target_os = "linux")]
pub fn set_icon(win: &Window) -> Result<()> {
    use gtk::{gdk_pixbuf::PixbufLoader, prelude::*};
    use tao::platform::unix::WindowExtUnix;
    let picture =
        include_bytes!("../../../ide/packages/desktop/one-c/web/brand/better-tools.png");
    let loader = PixbufLoader::new();
    // X11 does not take the full size of 512.
    loader.set_size(128, 128);
    loader.write(picture)?;
    loader.close()?;
    win.gtk_window().set_icon(loader.pixbuf().as_ref());
    Ok(())
}
