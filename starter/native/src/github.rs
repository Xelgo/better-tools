//! The list of releases and their files.
use crate::{
    curl::{self, Reply},
    proxy::Route,
};
use anyhow::{ensure, Context, Result};
use serde_json::Value;
use std::io::Read;

const RELEASES: &str = "https://api.github.com/repos/Xelgo/better-tools/releases";

pub fn open(url: &str, accept: &str, timeout: &str, route: &Route) -> Result<Reply> {
    let reply = curl::open(url, accept, timeout, route)?;
    ensure!(
        !reply.limited,
        tr!("Исчерпан лимит запросов GitHub. Повторите позже или выберите \"Из папки…\".")
    );
    ensure!(
        reply.status == 200,
        tr!("Не удалось получить выпуск с GitHub (HTTP {status}). Повторите позже.", { status: reply.status })
    );
    Ok(reply)
}

pub struct Asset {
    pub name: String,
    pub digest: String,
    pub id: u64,
    pub date: Option<String>,
}

pub fn assets(route: &Route) -> Result<Vec<Asset>> {
    let mut found = vec![];
    for page in 1.. {
        let url = format!("{RELEASES}?per_page=100&page={page}");
        let mut bytes = vec![];
        open(&url, "application/vnd.github+json", "25", route)?.read_to_end(&mut bytes)?;
        let releases = serde_json::from_slice::<Vec<Value>>(&bytes);
        let releases = releases
            .ok()
            .context(tr!("GitHub вернул неверный список выпусков."))?;
        let ready = releases
            .iter()
            .filter(|r| r["draft"] == false && r["prerelease"] == false);
        for release in ready {
            let date = release["published_at"].as_str().and_then(|s| s.get(..10));
            for asset in release["assets"].as_array().into_iter().flatten() {
                let digest = asset["digest"]
                    .as_str()
                    .and_then(|d| d.strip_prefix("sha256:"));
                if let (Some(name), Some(digest), Some(id)) =
                    (asset["name"].as_str(), digest, asset["id"].as_u64())
                {
                    found.push(Asset {
                        name: name.into(),
                        digest: digest.into(),
                        id,
                        date: date.map(String::from),
                    });
                }
            }
        }
        if releases.len() < 100 {
            break;
        }
    }
    Ok(found)
}

pub fn download(route: &Route, id: u64) -> Result<Reply> {
    open(
        &format!("{RELEASES}/assets/{id}"),
        "application/octet-stream",
        "60",
        route,
    )
}
