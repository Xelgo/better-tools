//! The menu of the starter window: the shared AppKit items with the texts of its own dictionary.
use crate::ui::Ui;
use tao::event_loop::EventLoopProxy;

#[path = "mac_menu.rs"]
mod mac_menu;

pub use mac_menu::Menu;

const NAME: &str = "Better Tools Starter";

pub fn install(proxy: EventLoopProxy<Ui>) -> Menu {
    mac_menu::install(mac_menu::Spec {
        labels: mac_menu::Labels {
            application: Box::new(|| NAME.into()),
            about: Box::new(|| tr!("О программе {name}", { name: NAME })),
            services: Box::new(|| tr!("Службы").into()),
            hide: Box::new(|| tr!("Скрыть {name}", { name: NAME })),
            hide_others: Box::new(|| tr!("Скрыть остальные").into()),
            show_all: Box::new(|| tr!("Показать все").into()),
            quit: Box::new(|| tr!("Завершить {name}", { name: NAME })),
            edit: Box::new(|| tr!("Правка").into()),
            undo: Box::new(|| tr!("Отменить", {}, "undo").into()),
            redo: Box::new(|| tr!("Повторить", {}, "redo").into()),
            cut: Box::new(|| tr!("Вырезать").into()),
            copy: Box::new(|| tr!("Копировать").into()),
            paste: Box::new(|| tr!("Вставить").into()),
            select_all: Box::new(|| tr!("Выделить всё").into()),
            window: Box::new(|| tr!("Окно").into()),
            minimize: Box::new(|| tr!("Свернуть").into()),
            zoom: Box::new(|| tr!("Развернуть").into()),
            close: Box::new(|| tr!("Закрыть окно").into()),
            front: Box::new(|| tr!("Все окна на передний план").into()),
        },
        shortcuts: mac_menu::Shortcuts::Menu,
        quit: Box::new(move || {
            let _ = proxy.send_event(Ui::Quit);
        }),
    })
}
