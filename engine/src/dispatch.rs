//! Bounded admission for original image requests. The host owns the browser
//! handles, viewport snapshots and timers. All times here are milliseconds.
const COMPACT: u32 = 1;
const ALREADY_FIRST: u32 = 2;
const STYLE: u32 = 4;
const APPLICATION: u32 = 8;
const DEPENDENCY: u32 = 16;
const LEAVE_FIRST: u32 = 1 << 16;

pub const VISIBLE: u32 = 2;
pub const UNKNOWN: u32 = 1;
pub const DISTANT: u32 = 0;

/// Coordinates relative to the viewport. Unresolved responsive sources and
/// zero-sized boxes never justify holding a request.
#[no_mangle]
pub extern "C" fn elan_rank(
    left: f64,
    top: f64,
    width: f64,
    height: f64,
    viewport_width: f64,
    viewport_height: f64,
) -> u32 {
    if ![left, top, width, height, viewport_width, viewport_height]
        .iter()
        .all(|n| n.is_finite())
        || width <= 0.0
        || height <= 0.0
        || viewport_width <= 0.0
        || viewport_height <= 0.0
    {
        UNKNOWN
    } else if top >= 1.25 * viewport_height {
        DISTANT
    } else if top < viewport_height && top + height > 0.0 && left < viewport_width && left + width > 0.0
    {
        VISIBLE
    } else {
        UNKNOWN
    }
}

/// Low 16 bits are the maximum hold. Reserve one ordinary slot behind CSS
/// when no visible image competes. Zero always means let the browser proceed.
#[no_mangle]
pub extern "C" fn elan_batch(count: u32, high: u32, low: u32, flags: u32) -> u32 {
    if !(3..=64).contains(&count) || low == 0 || low > count || high > count - low {
        return 0;
    }
    let busy = flags & (STYLE | APPLICATION | DEPENDENCY) != 0;
    if high == 0 {
        if !busy {
            return 0;
        }
        if flags & STYLE != 0 {
            return if low == 1 { 0 } else { LEAVE_FIRST | 220 };
        }
    }
    if flags & COMPACT != 0 && high > 1 && !busy {
        return if flags & ALREADY_FIRST != 0 { 0 } else { 12 };
    }
    if high > 0 && flags & APPLICATION != 0 {
        return 750;
    }
    220
}

/// Overlap the end of the visible transfer with the next request's setup.
/// Same 500 bytes/ms initial link estimate as the extension.
#[no_mangle]
pub extern "C" fn elan_tail_delay(length: u32, setup: u32, age: u32) -> u32 {
    let remaining = 450_u32.saturating_sub(age);
    if length == 0 {
        return remaining;
    }
    (length / 500).saturating_sub(setup).min(remaining)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unknown_geometry_is_never_held() {
        let rank = |y, h| elan_rank(0.0, y, 128.0, h, 1000.0, 800.0);
        assert_eq!(rank(799.0, 2.0), VISIBLE);
        assert_eq!(rank(800.0, 2.0), UNKNOWN);
        assert_eq!(rank(999.0, 2.0), UNKNOWN);
        assert_eq!(rank(1000.0, 2.0), DISTANT);
        assert_eq!(rank(1100.0, 0.0), UNKNOWN);
        assert_eq!(rank(f64::NAN, 10.0), UNKNOWN);
    }

    #[test]
    fn bounded_bursts_and_application_guards() {
        assert_eq!(elan_batch(2, 1, 1, 0), 0);
        assert_eq!(elan_batch(65, 1, 64, 0), 0);
        assert_eq!(elan_batch(5, 1, 4, 0), 220);
        assert_eq!(elan_batch(5, 0, 5, 0), 0);
        assert_eq!(elan_batch(5, 0, 4, STYLE), LEAVE_FIRST | 220);
        assert_eq!(elan_batch(5, 1, 4, APPLICATION), 750);
        assert_eq!(elan_batch(5, 2, 3, COMPACT), 12);
        assert_eq!(elan_batch(5, 2, 3, COMPACT | ALREADY_FIRST), 0);
        assert_eq!(elan_tail_delay(100_000, 80, 110), 120);
        assert_eq!(elan_tail_delay(0, 0, 451), 0);
        assert_eq!(elan_tail_delay(3_000_000, 20, 110), 340);
    }
}
