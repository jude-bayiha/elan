//! Schedule only supplemental byte ranges. The original response never waits.
const MIN: u32 = 512 * 1024;
const MAX: u32 = 16 * 1024 * 1024;
const LARGE: u32 = 6 * 1024 * 1024;
pub const PASS: u32 = 0;
pub const WAIT: u32 = 3;
pub const OFFSCREEN: u32 = 1;
pub const BUSY: u32 = 2;
pub const BACKOFF: u32 = 4;
pub const ALONE: u32 = 8;
pub const HIGHER_PENDING: u32 = 16;

/// 0: finish on the original stream. 1..2: extra streams. 3: sample again.
/// The caller has already checked public caching, credentials and validators.
#[no_mangle]
pub extern "C" fn elan_ranges(
    total: u32,
    position: u32,
    elapsed: u32,
    queued: u32,
    bytes_per_ms: u32,
    used: u32,
    flags: u32,
) -> u32 {
    if !(MIN..=MAX).contains(&total) || position > total / 4 || queued >= 2500 {
        return PASS;
    }
    if position < 32768 || elapsed < 96 {
        return WAIT;
    }
    if total < 1024 * 1024 {
        if elapsed < 160 {
            return WAIT;
        }
        if u64::from(total) * u64::from(elapsed) < u64::from(position) * 1200 {
            return PASS;
        }
    }
    let low = flags & OFFSCREEN != 0;
    let capacity = if bytes_per_ms < 375 || flags & BACKOFF != 0 {
        1
    } else {
        2
    };
    if used >= capacity
        || (low && (queued < 400 || used != 0 || flags & HIGHER_PENDING != 0))
        || (queued < 450 && flags & BUSY != 0)
    {
        return WAIT;
    }
    if !low && flags & ALONE != 0 && bytes_per_ms >= 1200 && total >= LARGE && capacity - used >= 2 {
        2
    } else {
        1
    }
}

/// Each part ends at the next cut (exclusive). Index zero belongs to Firefox.
/// Invalid inputs and out-of-plan indices have no cut.
#[no_mangle]
pub extern "C" fn elan_cut(total: u32, offset: u32, slots: u32, index: u32) -> u32 {
    if !(MIN..=MAX).contains(&total) || offset > total / 4 || !(1..=2).contains(&slots) {
        return 0;
    }
    let streams = if slots == 2 && total >= LARGE { 3 } else { 2 };
    if index == 0 || index > streams {
        return 0;
    }
    offset + (total - offset) * index / streams
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn no_extra_traffic_for_small_fast_or_advanced_responses() {
        assert_eq!(elan_ranges(128, 64, 1200, 0, 0, 0, 0), PASS);
        assert_eq!(elan_ranges(MIN, 100_000, 160, 0, 600, 0, 0), PASS);
        assert_eq!(elan_ranges(MIN, 60_000, 160, 0, 375, 0, 0), 1);
        assert_eq!(elan_ranges(MAX, MAX / 4 + 1, 180, 0, 500, 0, 0), PASS);
        assert_eq!(elan_ranges(MAX, 100_000, 90, 0, 2000, 0, 0), WAIT);
    }

    #[test]
    fn budgets_and_backoff_protect_foreground_work() {
        let slots = |wait, used, flags| elan_ranges(LARGE, 150_000, 112, wait, 1339, used, flags);
        assert_eq!(slots(0, 0, ALONE), 2);
        assert_eq!(slots(0, 0, ALONE | BACKOFF), 1);
        assert_eq!(slots(0, 1, BACKOFF), WAIT);
        assert_eq!(slots(449, 0, BUSY), WAIT);
        assert_eq!(slots(450, 0, BUSY), 1);
        assert_eq!(slots(500, 1, OFFSCREEN), WAIT);
        assert_eq!(slots(500, 0, OFFSCREEN | HIGHER_PENDING), WAIT);
        assert_eq!(slots(2500, 0, 0), PASS);
    }

    #[test]
    fn split_only_the_remaining_bytes_without_gaps() {
        for total in [MIN, 1_234_567, LARGE, MAX] {
            let offset = total / 7;
            let count = if total >= LARGE { 3 } else { 2 };
            assert_eq!(elan_cut(total, offset, 2, 1), offset + (total - offset) / count);
            assert_eq!(elan_cut(total, offset, 2, count), total);
            assert_eq!(elan_cut(total, offset, 2, count + 1), 0);
            assert_eq!(elan_cut(total, offset, 1, 2), total);
        }
        assert_eq!(elan_cut(MIN, MIN / 4 + 1, 1, 1), 0);
        assert_eq!(elan_cut(MAX, 0, u32::MAX, 1), 0);
    }
}
