//! The view that holds the WebView of a detached panel on macOS.
//!
//! AppKit sends a key to the first responder, which is the WebView of the panel, and WebKit passes
//! the keys that the page did not use up the responder chain. In the main window wry puts the
//! WebView into a view of its own (`WryWebViewParent`), whose `keyDown:` asks the main menu: only
//! through it do Cmd+A, Cmd+C, Cmd+V, Cmd+H, Cmd+M and Cmd+Q work. The window of a panel is built
//! here, so it needs a view of its own as well. A panel has no traffic lights to move and no
//! first-click setting of its own: only the keys are passed on.
use objc2::{define_class, msg_send, rc::Retained, DefinedClass, MainThreadMarker, MainThreadOnly};
use objc2_app_kit::{NSApplication, NSAutoresizingMaskOptions, NSEvent, NSView};

define_class!(
    // SAFETY: NSView has no subclassing requirements. AppKit sends keys on the main thread.
    #[unsafe(super = NSView)]
    #[thread_kind = MainThreadOnly]
    #[ivars = ()]
    pub struct PanelView;

    impl PanelView {
        /// The WebView keeps the keys that the page used. A key it leaves comes here and must
        /// reach the menu, as it does in the main window. A key that the menu does not take ends
        /// here, exactly as there: the window of the main page does not beep for it either.
        #[unsafe(method(keyDown:))]
        fn key_down(&self, event: &NSEvent) {
            let Some(mtm) = MainThreadMarker::new() else { return };
            let app = NSApplication::sharedApplication(mtm);
            if let Some(menu) = app.mainMenu() {
                menu.performKeyEquivalent(event);
            }
        }
    }
);

/// A view that fills `parent` and follows its size. The WebView of the panel goes into it, so the
/// keys that the page left reach the main menu. The window owns the view and releases it with
/// itself: nothing here keeps it alive.
pub fn holder(parent: &NSView) -> Retained<PanelView> {
    let mtm = MainThreadMarker::new().expect("AppKit requires the main thread");
    let frame = parent.bounds();
    let view = PanelView::alloc(mtm).set_ivars(());
    // SAFETY: NSView's initializer only reads the frame; the ivars are set before it.
    let view: Retained<PanelView> = unsafe { msg_send![super(view), initWithFrame: frame] };
    view.setAutoresizingMask(
        NSAutoresizingMaskOptions::ViewWidthSizable | NSAutoresizingMaskOptions::ViewHeightSizable,
    );
    parent.addSubview(&view);
    view
}
