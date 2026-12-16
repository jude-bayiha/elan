//! Élan's request policy. Pure decisions over small integers, without access to
//! URLs, credentials, payloads, clocks, sockets or browser objects.
#![cfg_attr(target_arch = "wasm32", no_std)]

#[cfg(target_arch = "wasm32")]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    core::arch::wasm32::unreachable()
}

pub mod dispatch;
pub mod ranges;

/// Stable input codes shared with the Firefox adapter.
pub mod kind {
    pub const DOCUMENT: u32 = 1;
    pub const STYLE: u32 = 2;
    pub const SCRIPT: u32 = 3;
    pub const FONT: u32 = 4;
    pub const DATA: u32 = 5;
    pub const IMAGE: u32 = 6;
    pub const MEDIA: u32 = 7;
}

pub mod signal {
    pub const BLOCKING: u32 = 1;
    pub const HIGH: u32 = 2;
    pub const LOW: u32 = 4;
    pub const BACKGROUND: u32 = 8;
    pub const URGENT: u32 = 16;
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u8)]
pub enum Reason {
    Default = 0,
    Protected = 1,
    Document = 2,
    Blocking = 3,
    Explicit = 4,
    Font = 5,
}

/// A channel already admitted by the adapter. Smaller priorities run first.
#[derive(Clone, Copy)]
pub struct Request {
    pub kind: u32,
    pub signals: u32,
    pub priority: i16,
}

#[derive(Clone, Copy)]
pub struct Pressure {
    /// Other unfinished channels for the same origin in this top-level tab.
    pub outstanding: u32,
    pub connection_limit: u32,
    /// The adapter owns one shared lease, returned on stop or cancellation.
    pub lease_available: bool,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Plan {
    pub priority: i16,
    pub urgent: bool,
    pub reason: Reason,
}

pub fn decide(request: Request, pressure: Pressure) -> Plan {
    use kind::*;
    use signal::*;
    let flags = request.signals;
    let (reason, target) = match request.kind {
        _ if flags & (LOW | BACKGROUND) != 0 => (Reason::Protected, request.priority),
        DOCUMENT => (Reason::Document, -20),
        STYLE | SCRIPT if flags & BLOCKING != 0 => (Reason::Blocking, -20),
        STYLE | SCRIPT | FONT | DATA | IMAGE if flags & HIGH != 0 => (Reason::Explicit, -15),
        FONT => (Reason::Font, -10),
        _ => (Reason::Default, request.priority),
    };
    // Only Firefox may decide whether to use additional connection capacity.
    // An outstanding count is a contention signal, not a socket count.
    let urgent = matches!(reason, Reason::Blocking | Reason::Explicit)
        && flags & URGENT == 0
        && pressure.lease_available
        && pressure.connection_limit > 0
        && pressure.outstanding >= pressure.connection_limit;
    Plan {
        priority: request.priority.min(target),
        urgent,
        reason,
    }
}

#[no_mangle]
pub extern "C" fn elan_abi() -> u32 {
    1
}

/// Low 16 bits = signed priority, bit 16 = grant, bits 17..24 = Reason.
/// No pointers or linear memory are exchanged across the host boundary.
#[no_mangle]
pub extern "C" fn elan_plan(
    kind: u32,
    signals: u32,
    priority: i32,
    outstanding: u32,
    connection_limit: u32,
    lease_available: u32,
) -> u32 {
    let plan = decide(
        Request {
            kind,
            signals,
            priority: priority as i16,
        },
        Pressure {
            outstanding,
            connection_limit,
            lease_available: lease_available == 1,
        },
    );
    (plan.priority as u16 as u32) | ((plan.urgent as u32) << 16) | ((plan.reason as u32) << 17)
}

#[cfg(test)]
mod tests {
    use super::kind::*;
    use super::signal::*;
    use super::*;

    #[test]
    fn respects_author_intent_and_native_rank() {
        for kind in DOCUMENT..=MEDIA {
            for signals in 0..32 {
                for priority in [i16::MIN, -20, -10, 0, 10, i16::MAX] {
                    let raw = elan_plan(kind, signals, priority.into(), 8, 8, 1);
                    assert!(raw as i16 <= priority);
                    if signals & (LOW | BACKGROUND) != 0 {
                        assert_eq!(raw as i16, priority);
                        assert_eq!(raw >> 16, 2);
                    }
                    if signals & URGENT != 0 {
                        assert_eq!((raw >> 16) & 1, 0);
                    }
                }
            }
        }
    }

    #[test]
    fn only_known_critical_work_gets_a_boost() {
        for (kind, flags, priority, reason) in [
            (DOCUMENT, 0, -20, Reason::Document),
            (STYLE, BLOCKING, -20, Reason::Blocking),
            (SCRIPT, BLOCKING, -20, Reason::Blocking),
            (FONT, 0, -10, Reason::Font),
            (IMAGE, HIGH, -15, Reason::Explicit),
            (DATA, HIGH, -15, Reason::Explicit),
            (DATA, 0, 0, Reason::Default),
            (SCRIPT, 0, 0, Reason::Default),
            (MEDIA, HIGH, 0, Reason::Default),
            (999, HIGH, 0, Reason::Default),
        ] {
            let raw = elan_plan(kind, flags, 0, 0, 8, 1);
            assert_eq!(raw as i16, priority);
            assert_eq!(raw >> 17, reason as u32);
            assert_eq!((raw >> 16) & 1, 0);
        }
    }

    #[test]
    fn urgent_start_requires_a_lease_and_pressure() {
        for (pending, limit, lease, expected) in [
            (7, 8, 1, 0),
            (8, 8, 1, 1),
            (8, 8, 0, 0),
            (8, 0, 1, 0),
            (2, 2, 1, 1),
        ] {
            let raw = elan_plan(STYLE, BLOCKING, 0, pending, limit, lease);
            assert_eq!((raw >> 16) & 1, expected);
            assert_eq!((elan_plan(FONT, 0, 0, pending, limit, lease) >> 16) & 1, 0);
        }
    }
}
