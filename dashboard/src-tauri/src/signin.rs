// Tandem's own sign-in page in a window of its own.
//
// The backend builds the authorize request (PKCE, state) and keeps the
// verifier. This window loads Tandem's page, the user signs in there, and the
// redirect that carries the code is caught here and never loaded. The
// password goes only to Tandem. The window is private (InPrivate on Windows),
// so nothing from the page outlives it except Tandem's session cookies, which
// are read the moment the code arrives and handed back with it; the backend
// keeps them in the keychain to renew the 30-minute token later.

use std::collections::HashMap;
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::Arc;

use serde::{Deserialize, Serialize};
use tauri::webview::cookie::Cookie;
use tauri::{AppHandle, LogicalPosition, LogicalSize, Manager, Url, WebviewUrl, WebviewWindowBuilder, WindowEvent};
use tokio::sync::mpsc;

pub const LABEL: &str = "tandem-sign-in";
// reloads of the authorize request one sign-in may make (Tandem's own web app
// got the code first, or its pages sent the user on into Source)
const MAX_RESTARTS: u32 = 3;
const WIDTH: f64 = 520.0;
const HEIGHT: f64 = 720.0;

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SignInRequest {
  authorize_url: String,
  redirect_uri: String,
  source_host: String,
  error_hosts: Vec<String>,
  cookie_urls: Vec<String>,
  country_cookie: CountryCookie,
  state: String,
}

#[derive(Deserialize)]
struct CountryCookie {
  name: String,
  value: String,
  domain: String,
}

#[derive(Serialize)]
pub struct CookiePair {
  name: String,
  value: String,
}

#[derive(Serialize)]
#[serde(tag = "kind", rename_all = "camelCase")]
pub enum SignInOutcome {
  #[serde(rename_all = "camelCase")]
  Complete {
    code: String,
    state: String,
    cookies: HashMap<String, Vec<CookiePair>>,
  },
  #[serde(rename_all = "camelCase")]
  Failed { error: String, description: Option<String> },
  Cancelled,
}

#[derive(Debug, PartialEq)]
enum Decision {
  Allow,
  Complete { code: String, state: String },
  Failed { error: String, description: Option<String> },
  Restart,
}

enum Event {
  Decided(Decision),
  Closed,
}

/// What the window does with each navigation, as the phone app's SignInFlow.
struct Rules {
  redirect_host: String,
  redirect_path: String,
  source_host: String,
  error_hosts: Vec<String>,
  state: String,
  restarts: AtomicU32,
}

fn query(url: &Url, key: &str) -> Option<String> {
  url.query_pairs().find(|(k, _)| k == key).map(|(_, v)| v.into_owned())
}

impl Rules {
  fn new(req: &SignInRequest, redirect: &Url) -> Self {
    Rules {
      redirect_host: redirect.host_str().unwrap_or_default().to_ascii_lowercase(),
      redirect_path: redirect.path().trim_end_matches('/').to_string(),
      source_host: req.source_host.to_ascii_lowercase(),
      error_hosts: req.error_hosts.iter().map(|h| h.to_ascii_lowercase()).collect(),
      state: req.state.clone(),
      restarts: AtomicU32::new(0),
    }
  }

  fn decide(&self, url: &Url) -> Decision {
    let host = url.host_str().unwrap_or_default().to_ascii_lowercase();
    let path = url.path().trim_end_matches('/');
    if host != self.redirect_host || path != self.redirect_path {
      // Tandem sends request errors (a refused scope) to its own error page
      if self.error_hosts.contains(&host) && path.ends_with("/authorize/error") {
        if let Some(error) = query(url, "error") {
          return Decision::Failed { error, description: query(url, "error_description") };
        }
        return Decision::Allow;
      }
      // signed in, but Tandem's pages went on into Source: ask for our code again
      if host == self.source_host {
        return self.restart();
      }
      return Decision::Allow;
    }
    let state = query(url, "state");
    if let Some(error) = query(url, "error") {
      // an error meant for Tandem's own web app is not about this sign-in
      if state.as_deref().is_some_and(|s| s != self.state) {
        return self.restart();
      }
      return Decision::Failed { error, description: query(url, "error_description") };
    }
    let Some(code) = query(url, "code") else {
      return Decision::Allow;
    };
    match state {
      Some(state) if state == self.state => Decision::Complete { code, state },
      // Tandem's own web app's callback, not ours: the session exists now
      _ => self.restart(),
    }
  }

  fn restart(&self) -> Decision {
    if self.restarts.fetch_add(1, Ordering::SeqCst) < MAX_RESTARTS {
      Decision::Restart
    } else {
      Decision::Allow
    }
  }
}

/// cookie parts are plain tokens; anything else is refused before it goes into a script
fn plain(s: &str) -> bool {
  !s.is_empty() && s.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '_'))
}

/// size and place the window on the monitor the dashboard is on, so it fits
/// the small 1280x400 screen as well as a desktop monitor
fn placement(app: &AppHandle) -> (LogicalSize<f64>, Option<LogicalPosition<f64>>) {
  let monitor = app
    .get_webview_window("main")
    .and_then(|w| w.current_monitor().ok().flatten());
  let Some(m) = monitor else {
    return (LogicalSize::new(WIDTH, HEIGHT), None);
  };
  let scale = m.scale_factor();
  let size = m.size().to_logical::<f64>(scale);
  let origin = m.position().to_logical::<f64>(scale);
  let w = WIDTH.min(size.width - 40.0).max(320.0);
  let h = HEIGHT.min(size.height - 60.0).max(320.0);
  let x = origin.x + (size.width - w) / 2.0;
  let y = origin.y + ((size.height - h) / 2.0).max(0.0);
  (LogicalSize::new(w, h), Some(LogicalPosition::new(x, y)))
}

#[tauri::command]
pub async fn tandem_sign_in(app: AppHandle, request: SignInRequest) -> Result<SignInOutcome, String> {
  if let Some(open) = app.get_webview_window(LABEL) {
    let _ = open.set_focus();
    return Err("A Tandem sign-in window is already open.".into());
  }
  let authorize: Url = request.authorize_url.parse().map_err(|e| format!("Bad sign-in address: {e}"))?;
  let redirect: Url = request.redirect_uri.parse().map_err(|e| format!("Bad redirect address: {e}"))?;
  if authorize.scheme() != "https" || redirect.scheme() != "https" {
    return Err("Tandem's sign-in must use https.".into());
  }
  let country = &request.country_cookie;
  if !(plain(&country.name) && plain(&country.value) && plain(&country.domain)) {
    return Err("Bad country cookie.".into());
  }
  // Tandem's page won't continue a sign-in until it knows the country, which
  // its own country picker sets. Set as a cookie below; this script is the
  // fallback for a page that reads it before the cookie store has it.
  let country_script = format!(
    "(function(){{try{{if(location.hostname.endsWith('{d}')&&document.cookie.indexOf('{n}=')<0)\
     {{document.cookie='{n}={v}; domain={d}; path=/; max-age=31536000; secure; samesite=lax';}}}}catch(e){{}}}})();",
    n = country.name,
    v = country.value,
    d = country.domain
  );

  let rules = Arc::new(Rules::new(&request, &redirect));
  let (tx, mut rx) = mpsc::unbounded_channel::<Event>();
  let nav_tx = tx.clone();
  let nav_rules = rules.clone();
  let (size, position) = placement(&app);

  let mut builder = WebviewWindowBuilder::new(&app, LABEL, WebviewUrl::External("about:blank".parse().unwrap()))
    .title("Sign in to Tandem")
    .inner_size(size.width, size.height)
    .min_inner_size(320.0, 320.0)
    .resizable(true)
    .focused(true)
    .incognito(true)
    .initialization_script(country_script)
    .on_navigation(move |url| match nav_rules.decide(url) {
      Decision::Allow => true,
      other => {
        let _ = nav_tx.send(Event::Decided(other));
        false
      }
    });
  builder = match position {
    Some(p) => builder.position(p.x, p.y),
    None => builder.center(),
  };
  let window = builder.build().map_err(|e| format!("Could not open the sign-in window: {e}"))?;
  window.on_window_event(move |event| {
    if let WindowEvent::Destroyed = event {
      let _ = tx.send(Event::Closed);
    }
  });

  let cookie = Cookie::build((country.name.clone(), country.value.clone()))
    .domain(country.domain.clone())
    .path("/")
    .secure(true)
    .build();
  if let Err(e) = window.set_cookie(cookie) {
    log::warn!("Country cookie not set ({e}); the page script sets it instead");
  }
  if let Err(e) = window.navigate(authorize.clone()) {
    let _ = window.destroy();
    return Err(format!("Could not load Tandem's sign-in page: {e}"));
  }

  let outcome = loop {
    match rx.recv().await {
      Some(Event::Decided(Decision::Restart)) => {
        let _ = window.navigate(authorize.clone());
      }
      Some(Event::Decided(Decision::Complete { code, state })) => {
        // read here, in an async command: on Windows reading cookies from a
        // synchronous handler deadlocks webview2
        let mut cookies = HashMap::new();
        for raw in &request.cookie_urls {
          let Ok(url) = raw.parse::<Url>() else { continue };
          match window.cookies_for_url(url) {
            Ok(list) => {
              let pairs: Vec<CookiePair> = list
                .into_iter()
                .map(|c| CookiePair { name: c.name().to_string(), value: c.value().to_string() })
                .filter(|c| !c.name.is_empty() && !c.value.is_empty())
                .collect();
              cookies.insert(raw.clone(), pairs);
            }
            Err(e) => log::warn!("Could not read the sign-in session for {raw}: {e}"),
          }
        }
        let _ = window.destroy();
        break SignInOutcome::Complete { code, state, cookies };
      }
      Some(Event::Decided(Decision::Failed { error, description })) => {
        let _ = window.destroy();
        break SignInOutcome::Failed { error, description };
      }
      Some(Event::Decided(Decision::Allow)) => {}
      Some(Event::Closed) | None => break SignInOutcome::Cancelled,
    }
  };
  Ok(outcome)
}

/// closes a sign-in window left open when the dashboard closes
pub fn close(app: &AppHandle) {
  if let Some(w) = app.get_webview_window(LABEL) {
    let _ = w.destroy();
  }
}

#[cfg(test)]
mod tests {
  use super::*;

  fn rules() -> Rules {
    let req = SignInRequest {
      authorize_url: "https://tdcservices.tandemdiabetes.com/accounts/api/connect/authorize?x=1".into(),
      redirect_uri: "https://sso.tandemdiabetes.com/auth/callback".into(),
      source_host: "source.tandemdiabetes.com".into(),
      error_hosts: vec!["sso.tandemdiabetes.com".into(), "tdcservices.tandemdiabetes.com".into()],
      cookie_urls: vec![],
      country_cookie: CountryCookie { name: "td_origin_country".into(), value: "US".into(), domain: "tandemdiabetes.com".into() },
      state: "S".into(),
    };
    let redirect = req.redirect_uri.parse().unwrap();
    Rules::new(&req, &redirect)
  }

  fn d(r: &Rules, url: &str) -> Decision {
    r.decide(&url.parse().unwrap())
  }

  #[test]
  fn our_callback_completes() {
    let r = rules();
    assert_eq!(
      d(&r, "https://sso.tandemdiabetes.com/auth/callback?code=C1&state=S"),
      Decision::Complete { code: "C1".into(), state: "S".into() }
    );
  }

  #[test]
  fn someone_elses_callback_restarts_at_most_three_times() {
    let r = rules();
    for _ in 0..MAX_RESTARTS {
      assert_eq!(d(&r, "https://sso.tandemdiabetes.com/auth/callback/?code=C9&state=theirs"), Decision::Restart);
    }
    assert_eq!(d(&r, "https://sso.tandemdiabetes.com/auth/callback?code=C9&state=theirs"), Decision::Allow);
  }

  #[test]
  fn an_error_for_someone_elses_sign_in_restarts() {
    let r = rules();
    assert_eq!(d(&r, "https://sso.tandemdiabetes.com/auth/callback?error=login_required&state=theirs"), Decision::Restart);
    assert_eq!(
      d(&r, "https://sso.tandemdiabetes.com/auth/callback?error=login_required&state=S"),
      Decision::Failed { error: "login_required".into(), description: None }
    );
  }

  #[test]
  fn landing_in_source_restarts() {
    assert_eq!(d(&rules(), "https://source.tandemdiabetes.com/dashboard"), Decision::Restart);
  }

  #[test]
  fn errors_are_reported() {
    let r = rules();
    assert_eq!(
      d(&r, "https://sso.tandemdiabetes.com/auth/callback?error=access_denied&error_description=No"),
      Decision::Failed { error: "access_denied".into(), description: Some("No".into()) }
    );
    assert_eq!(
      d(&r, "https://tdcservices.tandemdiabetes.com/accounts/authorize/error?error=invalid_scope"),
      Decision::Failed { error: "invalid_scope".into(), description: None }
    );
  }

  #[test]
  fn the_sign_in_pages_load() {
    let r = rules();
    assert_eq!(d(&r, "https://sso.tandemdiabetes.com/"), Decision::Allow);
    assert_eq!(d(&r, "https://tdcservices.tandemdiabetes.com/accounts/login?ReturnUrl=x"), Decision::Allow);
    assert_eq!(d(&r, "about:blank"), Decision::Allow);
  }

  #[test]
  fn cookie_parts_must_be_plain() {
    assert!(plain("td_origin_country") && plain("tandemdiabetes.com") && plain("US"));
    assert!(!plain("US'; alert(1)//") && !plain(""));
  }
}
