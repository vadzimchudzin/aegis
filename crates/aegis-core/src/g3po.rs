//! Read-only link to GOLD-3Po, the gold liquidity-zone and footprint desk running on the same
//! computer.
//!
//! GOLD-3Po already reads the MT5 terminal and draws 3-7 rated liquidity zones around price. AEGIS
//! reads those zones so a strategy card can place entries and stops at levels other participants
//! defend, instead of at an arbitrary distance. The link only reads: it never changes GOLD-3Po
//! settings, never sends ingest data and never trades. A zone is evidence for entry precision; it
//! is not a signal on its own and has to pass the same statistical gate as any other feature.
//!
//! The address must be a loopback `http://` URL (GOLD-3Po listens on `127.0.0.1:8787` by default),
//! so nothing here can be pointed at a remote host. Redirects are refused.

use std::time::Duration;

use serde::{Deserialize, Serialize};
use serde_json::Value;

pub const DEFAULT_URL: &str = "http://127.0.0.1:8787";
const MAX_BODY: usize = 1 << 20;

/// Which side's resting orders a zone holds, in GOLD-3Po's own terms: buy-side liquidity sits
/// above price at swing highs (resistance), sell-side liquidity below at swing lows (support).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Liquidity {
    BuySide,
    SellSide,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Zone {
    pub id: String,
    pub liquidity: Liquidity,
    pub low: f64,
    pub high: f64,
    /// 0..1 ranking score from GOLD-3Po (touches, reaction, confluence, recency, volume). It is a
    /// rank, not a calibrated probability.
    pub strength: f64,
    /// UNTESTED, TESTED, SWEPT, FLIPPED, NEAR PRICE or AT PRICE.
    pub state: String,
    pub label: String,
}

impl Zone {
    pub fn mid(&self) -> f64 {
        (self.low + self.high) / 2.0
    }

    pub fn contains(&self, price: f64) -> bool {
        price >= self.low && price <= self.high
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct ZoneMap {
    pub interval_minutes: u32,
    pub last_price: Option<f64>,
    pub generated_at: Option<String>,
    pub zones: Vec<Zone>,
}

/// The zones that matter for one price: what it is sitting in, and the nearest level each way.
#[derive(Clone, Debug, Default, PartialEq, Serialize)]
pub struct ZoneContext {
    pub inside: Option<Zone>,
    pub support: Option<Zone>,
    pub resistance: Option<Zone>,
}

impl ZoneMap {
    /// Nearest zone fully below `price` (support), nearest fully above (resistance), and any zone
    /// price is inside. Zones weaker than `min_strength` are ignored.
    pub fn context(&self, price: f64, min_strength: f64) -> ZoneContext {
        let strong = self.zones.iter().filter(|z| z.strength >= min_strength);
        let mut out = ZoneContext::default();
        for zone in strong {
            if zone.contains(price) {
                if out.inside.as_ref().is_none_or(|z| zone.strength > z.strength) {
                    out.inside = Some(zone.clone());
                }
            } else if zone.high < price {
                if out.support.as_ref().is_none_or(|z| zone.high > z.high) {
                    out.support = Some(zone.clone());
                }
            } else if out.resistance.as_ref().is_none_or(|z| zone.low < z.low) {
                out.resistance = Some(zone.clone());
            }
        }
        out
    }

    /// A stop placed beyond the nearest defended level: below the support zone for a long, above
    /// the resistance zone for a short, by `buffer` price units. `None` when there is no such zone,
    /// so the caller keeps its own stop rule instead of inventing a level.
    pub fn stop_beyond_zone(&self, side: &str, entry: f64, min_strength: f64, buffer: f64) -> Option<f64> {
        let context = self.context(entry, min_strength);
        match side {
            "long" => context.support.map(|z| z.low - buffer.abs()),
            "short" => context.resistance.map(|z| z.high + buffer.abs()),
            _ => None,
        }
    }
}

/// Parse a `/v1/chart/zones` reply. Malformed zones are dropped one by one; a reply without a zone
/// list is an error.
pub fn parse_zones(body: &Value) -> Result<ZoneMap, String> {
    if let Some(error) = body.get("error").and_then(Value::as_str) {
        return Err(match error {
            "license_required" => "GOLD-3Po licence is not active".into(),
            other => format!("GOLD-3Po refused the request: {other}"),
        });
    }
    let list = body
        .get("zones")
        .and_then(Value::as_array)
        .ok_or("GOLD-3Po reply has no zone list")?;
    let zones = list
        .iter()
        .filter_map(|z| {
            let low = z.get("low")?.as_f64()?;
            let high = z.get("high")?.as_f64()?;
            let strength = z.get("strength")?.as_f64()?;
            if !(low.is_finite() && high.is_finite() && low > 0.0 && low <= high && (0.0..=1.0).contains(&strength)) {
                return None;
            }
            let liquidity = match z.get("side")?.as_str()? {
                "buy" => Liquidity::BuySide,
                "sell" => Liquidity::SellSide,
                _ => return None,
            };
            let text = |key: &str| z.get(key).and_then(Value::as_str).unwrap_or_default().to_string();
            Some(Zone {
                id: text("id"),
                liquidity,
                low,
                high,
                strength,
                state: text("state"),
                label: text("label"),
            })
        })
        .collect();
    let interval_minutes = body
        .get("intervalMs")
        .and_then(Value::as_u64)
        .map_or(0, |ms| u32::try_from(ms / 60_000).unwrap_or(0));
    Ok(ZoneMap {
        interval_minutes,
        last_price: body.get("lastPrice").and_then(Value::as_f64).filter(|p| p.is_finite()),
        generated_at: body.get("generatedAt").and_then(Value::as_str).map(str::to_string),
        zones,
    })
}

fn loopback_base(url: &str) -> Result<String, String> {
    let trimmed = url.trim().trim_end_matches('/');
    let rest = trimmed
        .strip_prefix("http://")
        .ok_or("GOLD-3Po address must start with http:// (it runs on this computer)")?;
    let host_port = rest.split('/').next().unwrap_or_default();
    let host = if let Some(stripped) = host_port.strip_prefix('[') {
        stripped.split(']').next().unwrap_or_default()
    } else {
        host_port.split(':').next().unwrap_or_default()
    };
    if !matches!(host, "127.0.0.1" | "localhost" | "::1") || rest.contains('@') || rest.contains('/') {
        return Err("GOLD-3Po address must be this computer, for example http://127.0.0.1:8787".into());
    }
    Ok(trimmed.to_string())
}

pub struct G3po {
    base: String,
    http: reqwest::Client,
}

impl G3po {
    pub fn new(url: &str) -> Result<Self, String> {
        let base = loopback_base(url)?;
        let http = reqwest::Client::builder()
            .connect_timeout(Duration::from_secs(2))
            .timeout(Duration::from_secs(8))
            .redirect(reqwest::redirect::Policy::none())
            .no_proxy()
            .build()
            .map_err(|e| format!("HTTP client failed: {e}"))?;
        Ok(Self { base, http })
    }

    /// Current XAUUSD zones from the MT5 feed for one timeframe (1 to 1440 minutes).
    pub async fn zones(&self, interval_minutes: u32) -> Result<ZoneMap, String> {
        if !(1..=1440).contains(&interval_minutes) {
            return Err("timeframe must be between 1 and 1440 minutes".into());
        }
        let url = format!(
            "{}/v1/chart/zones?symbol=XAUUSD&source=mt5&intervalMs={}",
            self.base,
            u64::from(interval_minutes) * 60_000
        );
        let response = self
            .http
            .get(url)
            .send()
            .await
            .map_err(|_| "GOLD-3Po is not reachable; is it running?".to_string())?;
        let bytes = response
            .bytes()
            .await
            .map_err(|_| "GOLD-3Po reply was cut off".to_string())?;
        if bytes.len() > MAX_BODY {
            return Err("GOLD-3Po reply is too large".into());
        }
        let body: Value = serde_json::from_slice(&bytes).map_err(|_| "GOLD-3Po reply is not JSON".to_string())?;
        parse_zones(&body)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn reply() -> Value {
        json!({
            "symbol": "XAUUSD", "source": "mt5", "intervalMs": 900000, "lastPrice": 2650.4,
            "generatedAt": "2026-12-01T10:00:00.000Z",
            "zones": [
                {"id": "LQ-sell-2640.00", "side": "sell", "low": 2639.5, "high": 2640.5, "strength": 0.81, "state": "TESTED", "label": "Swing low"},
                {"id": "LQ-sell-2645.00", "side": "sell", "low": 2644.6, "high": 2645.4, "strength": 0.30, "state": "UNTESTED", "label": "Weak low"},
                {"id": "LQ-buy-2660.00", "side": "buy", "low": 2659.5, "high": 2660.5, "strength": 0.72, "state": "UNTESTED", "label": "Swing high"},
                {"id": "LQ-buy-2650.00", "side": "buy", "low": 2650.0, "high": 2650.8, "strength": 0.55, "state": "AT PRICE", "label": "Session high"},
                {"id": "bad", "side": "buy", "low": 2700.0, "high": 2690.0, "strength": 0.9},
                {"id": "bad2", "side": "middle", "low": 1.0, "high": 2.0, "strength": 0.9},
                {"id": "bad3", "side": "sell", "low": 1.0, "high": 2.0, "strength": 3.0}
            ]
        })
    }

    #[test]
    fn malformed_zones_are_dropped_and_the_rest_kept() {
        let map = parse_zones(&reply()).unwrap();
        assert_eq!(map.zones.len(), 4);
        assert_eq!(map.interval_minutes, 15);
        assert_eq!(map.last_price, Some(2650.4));
        assert_eq!(map.zones[0].liquidity, Liquidity::SellSide);
    }

    #[test]
    fn context_finds_the_zone_price_is_in_and_the_nearest_level_each_way() {
        let map = parse_zones(&reply()).unwrap();
        let context = map.context(2650.4, 0.5);
        assert_eq!(context.inside.unwrap().id, "LQ-buy-2650.00");
        // The weak 2645 low is skipped at this strength floor.
        assert_eq!(context.support.unwrap().id, "LQ-sell-2640.00");
        assert_eq!(context.resistance.unwrap().id, "LQ-buy-2660.00");
        let loose = map.context(2650.4, 0.0);
        assert_eq!(loose.support.unwrap().id, "LQ-sell-2645.00");
    }

    #[test]
    fn stops_go_beyond_the_defended_level_or_nowhere() {
        let map = parse_zones(&reply()).unwrap();
        assert_eq!(map.stop_beyond_zone("long", 2650.4, 0.5, 0.3), Some(2639.2));
        assert_eq!(map.stop_beyond_zone("short", 2650.4, 0.5, 0.3), Some(2660.8));
        assert_eq!(map.stop_beyond_zone("short", 2650.4, 0.95, 0.3), None);
        assert_eq!(map.stop_beyond_zone("flat", 2650.4, 0.5, 0.3), None);
    }

    #[test]
    fn refusals_are_reported_in_plain_words() {
        let err = parse_zones(&json!({"error": "license_required"})).unwrap_err();
        assert!(err.contains("licence"));
        assert!(parse_zones(&json!({"ok": true})).is_err());
    }

    #[test]
    fn only_this_computer_can_be_addressed() {
        assert!(G3po::new("http://127.0.0.1:8787").is_ok());
        assert!(G3po::new("http://localhost:8787/").is_ok());
        assert!(G3po::new("http://[::1]:8787").is_ok());
        assert!(G3po::new("https://127.0.0.1:8787").is_err());
        assert!(G3po::new("http://192.168.1.5:8787").is_err());
        assert!(G3po::new("http://127.0.0.1.evil.com:8787").is_err());
        assert!(G3po::new("http://user@127.0.0.1:8787").is_err());
        assert!(G3po::new("http://127.0.0.1:8787/v1/other").is_err());
    }

    #[tokio::test]
    async fn reads_zones_from_a_running_desk() {
        use std::io::{Read, Write};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let body = reply().to_string();
        let server = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = [0u8; 2048];
            let n = stream.read(&mut request).unwrap();
            let head = String::from_utf8_lossy(&request[..n]).to_string();
            let response = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                body.len(),
                body
            );
            stream.write_all(response.as_bytes()).unwrap();
            head
        });
        let desk = G3po::new(&format!("http://127.0.0.1:{port}")).unwrap();
        let map = desk.zones(15).await.unwrap();
        assert_eq!(map.zones.len(), 4);
        let head = server.join().unwrap();
        assert!(
            head.starts_with("GET /v1/chart/zones?symbol=XAUUSD&source=mt5&intervalMs=900000 "),
            "{head}"
        );
        assert!(desk.zones(0).await.is_err());
    }
}
