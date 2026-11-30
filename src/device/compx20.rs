//! Compx 20-byte battery exchange on the `3554:FA09` 2.4 GHz receiver.
//!
//! Report `0x13`, command `0x4A`; the keyboard is asked its model with command
//! `0x05` before any reading is claimed, because that receiver id is shared by
//! several retail keyboards. Wire facts cross-checked with the sanshoku spec
//! 013 contract (AULA F75 on the same receiver, MIT) and measured here on a
//! 凌豹 K98 Pro; see docs/DEVICE-SUPPORT.md. Only the two read-only questions
//! are sent; no normal keyboard input collection is opened.
use super::{
    Cancellation, DeviceError, PowerState, Reading,
    diagnostics::Collection,
    vendor_hid::{Adapter, Profile, Transport, number},
};

const NAME: &str = "凌豹 K98 Pro";
const GENERIC_NAME: &str = "2.4G 无线键盘";
const REPORT_ID: u8 = 0x13;
const REPORT_LEN: usize = 20;
const COMMAND_BATTERY: u8 = 0x4a;
const COMMAND_MODEL: u8 = 0x05;
const LEVEL_AT: usize = 5;
const STATE_AT: usize = 6;
const MODEL_AT: usize = 10;
/// The K98 Pro answers model `0x12`; a receiver is shared, so an unknown model
/// is left unclaimed instead of being named after this keyboard.
const MODEL_K98_PRO: u8 = 0x12;
/// Running on the internal battery.
const STATE_BATTERY: u8 = 0x01;
/// On its cable; the receiver pins the level at 100, so it is not a level.
const STATE_CABLE: u8 = 0x10;

fn identify(c: &Collection) -> Option<Profile> {
    let vid = number(c, "vid")?;
    let pid = number(c, "pid")?;
    (vid == 0x3554 && pid == 0xfa09).then_some(Profile {
        name: NAME,
        vid,
        pid,
        wireless: true,
    })
}

fn accepts(c: &Collection) -> bool {
    [
        ("usage_page", 0xff02),
        ("usage", 2),
        ("input_report_bytes", REPORT_LEN as u16),
        ("output_report_bytes", REPORT_LEN as u16),
    ]
    .into_iter()
    .all(|(k, v)| number(c, k) == Some(v))
}

/// Report id, command, empty body, then the sum of the nineteen bytes before it.
fn request(command: u8) -> [u8; REPORT_LEN] {
    let mut b = [0u8; REPORT_LEN];
    b[0] = REPORT_ID;
    b[1] = command;
    b[REPORT_LEN - 1] = checksum(&b);
    b
}

fn checksum(b: &[u8]) -> u8 {
    b[..REPORT_LEN - 1]
        .iter()
        .fold(0u8, |sum, x| sum.wrapping_add(*x))
}

fn answers(b: &[u8], command: u8) -> bool {
    b.len() == REPORT_LEN
        && b[0] == REPORT_ID
        && b[1] & 0x7f == command
        && checksum(b) == b[REPORT_LEN - 1]
}

/// Send one question and take the first report that answers it. The receiver
/// pushes unrelated `0x13` frames unasked, so a frame is recognised, not
/// merely received; the query itself can also be echoed back.
fn exchange(
    io: &dyn Transport,
    command: u8,
    cancel: &Cancellation,
) -> Result<Option<Vec<u8>>, DeviceError> {
    let question = request(command);
    io.output(&question)?;
    for _ in 0..32 {
        cancel.check()?;
        let Some(report) = io.input(REPORT_LEN)? else {
            return Ok(None);
        };
        if answers(&report, command) && report != question {
            return Ok(Some(report));
        }
    }
    Ok(None)
}

fn query(
    _profile: Profile,
    io: &dyn Transport,
    cancel: &Cancellation,
) -> Result<Reading, DeviceError> {
    cancel.check()?;
    io.drain(REPORT_LEN)?;
    let Some(model) = exchange(io, COMMAND_MODEL, cancel)? else {
        return Err(DeviceError::Unavailable(
            "键盘休眠或未连接：型号查询无回复".into(),
        ));
    };
    if model[MODEL_AT] != MODEL_K98_PRO {
        return Err(DeviceError::Unsupported(format!(
            "接收器上的键盘型号 0x{:02X} 未适配",
            model[MODEL_AT]
        )));
    }
    let Some(reply) = exchange(io, COMMAND_BATTERY, cancel)? else {
        return Err(DeviceError::Unavailable(
            "键盘休眠或未连接：电量查询无回复".into(),
        ));
    };
    let percent = reply[LEVEL_AT];
    match reply[STATE_AT] {
        STATE_BATTERY => {
            if percent == 0 || percent > 100 {
                return Err(DeviceError::Protocol(format!(
                    "电量百分比超出范围：{percent}"
                )));
            }
            Reading::from_percent(NAME.into(), percent, PowerState::Discharging)
        }
        // The pinned 100 is the receiver's placeholder, not the battery's value.
        STATE_CABLE => Err(DeviceError::Unavailable(
            "键盘在充电线上，接收器把电量固定为100%：暂无可靠读数".into(),
        )),
        state => Err(DeviceError::Protocol(format!("未知电源状态 0x{state:02X}"))),
    }
}

pub(super) const ADAPTER: Adapter = Adapter {
    name: "compx20",
    kind: super::DeviceKind::Keyboard,
    unconfirmed_name: Some(GENERIC_NAME),
    identify,
    accepts,
    feature_only: false,
    query,
};

#[cfg(test)]
mod tests {
    use super::super::{
        diagnostics::Field,
        vendor_hid::tests::{Script, Step, collection},
    };
    use super::*;
    fn profile() -> Profile {
        identify(&collection(0x3554, 0xfa09, "fixture")).unwrap()
    }
    fn endpoint() -> Collection {
        let mut c = collection(0x3554, 0xfa09, "fixture");
        for (k, v) in [
            ("usage_page", 0xff02),
            ("usage", 2),
            ("input_report_bytes", 20),
            ("output_report_bytes", 20),
        ] {
            c.fields.insert(k, Field::number(v, "fixture"));
        }
        c
    }
    fn reply(command: u8, level: u8, state: u8) -> Vec<u8> {
        let mut b = vec![0u8; REPORT_LEN];
        b[0] = REPORT_ID;
        b[1] = command;
        b[2] = 1;
        b[4] = 2;
        b[LEVEL_AT] = level;
        b[STATE_AT] = state;
        b[REPORT_LEN - 1] = checksum(&b);
        b
    }
    fn model_reply(model: u8) -> Vec<u8> {
        let mut b = vec![0u8; REPORT_LEN];
        b[0] = REPORT_ID;
        b[1] = COMMAND_MODEL;
        b[2] = 1;
        b[4] = 0x0a;
        b[5] = 3;
        b[9] = 2;
        b[MODEL_AT] = model;
        b[11] = 1;
        b[REPORT_LEN - 1] = checksum(&b);
        b
    }
    #[test]
    fn questions_match_the_published_and_measured_contract() {
        assert_eq!(
            request(COMMAND_BATTERY),
            [
                0x13, 0x4a, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0x5d
            ]
        );
        assert_eq!(
            request(COMMAND_MODEL),
            [
                0x13, 0x05, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0x18
            ]
        );
    }
    #[test]
    fn only_the_dedicated_twenty_byte_vendor_collection_is_eligible() {
        let c = endpoint();
        assert!(accepts(&c));
        for (k, v) in [
            ("usage_page", 0x0001),
            ("usage", 6),
            ("input_report_bytes", 21),
            ("output_report_bytes", 0),
        ] {
            let mut changed = c.clone();
            changed.fields.insert(k, Field::number(v, "fixture"));
            assert!(!accepts(&changed));
        }
        assert!(identify(&collection(0x3554, 0xfa0a, "fixture")).is_none());
        assert!(identify(&collection(0x3555, 0xfa09, "fixture")).is_none());
    }
    #[test]
    fn measured_replies_decode_level_power_and_model() {
        let on_battery = [
            0x13, 0x4a, 0x01, 0x00, 0x02, 0x61, 0x01, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0xc2,
        ];
        assert!(answers(&on_battery, COMMAND_BATTERY));
        assert_eq!(on_battery[LEVEL_AT], 97);
        let local = reply(COMMAND_BATTERY, 100, STATE_BATTERY);
        assert!(answers(&local, COMMAND_BATTERY));
        let model = model_reply(MODEL_K98_PRO);
        assert!(answers(&model, COMMAND_MODEL));
        assert_eq!(model[MODEL_AT], MODEL_K98_PRO);
        // Measured model frame from the local keyboard.
        let measured_model = [
            0x13, 0x05, 0x01, 0x00, 0x0a, 0x03, 0, 0, 0, 0x02, 0x12, 0x01, 0, 0, 0, 0, 0, 0, 0,
            0x3b,
        ];
        assert!(answers(&measured_model, COMMAND_MODEL));
        assert_eq!(measured_model[MODEL_AT], MODEL_K98_PRO);
    }
    #[test]
    fn checksum_echo_status_frames_and_truncation_are_recognised_or_refused() {
        let good = reply(COMMAND_BATTERY, 97, STATE_BATTERY);
        assert!(answers(&good, COMMAND_BATTERY));
        assert!(!answers(&good, COMMAND_MODEL));
        let mut corrupt = good.clone();
        corrupt[LEVEL_AT] = 98;
        assert!(!answers(&corrupt, COMMAND_BATTERY));
        // The receiver's unasked 0x0A status frame on the same report id.
        let mut status = vec![0u8; REPORT_LEN];
        status[0] = 0x13;
        status[1] = 0x0a;
        status[4] = 4;
        status[5] = 5;
        status[6] = 0x64;
        status[7] = 1;
        status[REPORT_LEN - 1] = checksum(&status);
        assert!(!answers(&status, COMMAND_BATTERY));
        assert!(!answers(&good[..REPORT_LEN - 1], COMMAND_BATTERY));
        // The request echoed back is not a reading.
        assert!(answers(&request(COMMAND_BATTERY), COMMAND_BATTERY));
    }
    #[test]
    fn model_gate_names_only_the_measured_keyboard() {
        let io = Script::new(vec![
            Step::Drain,
            Step::Output(request(COMMAND_MODEL).to_vec()),
            Step::Input(Some(model_reply(0xcd))),
        ]);
        assert!(matches!(
            query(profile(), &io, &Cancellation::default()),
            Err(DeviceError::Unsupported(_))
        ));
        io.done();
        let io = Script::new(vec![
            Step::Drain,
            Step::Output(request(COMMAND_MODEL).to_vec()),
            Step::Input(None),
        ]);
        assert!(matches!(
            query(profile(), &io, &Cancellation::default()),
            Err(DeviceError::Unavailable(_))
        ));
        io.done();
    }
    #[test]
    fn complete_transaction_decodes_cable_battery_and_silence() {
        let io = Script::new(vec![
            Step::Drain,
            Step::Output(request(COMMAND_MODEL).to_vec()),
            Step::Input(Some(model_reply(MODEL_K98_PRO))),
            Step::Output(request(COMMAND_BATTERY).to_vec()),
            Step::Input(Some(vec![
                0x13, 0x0a, 1, 0, 4, 5, 0x64, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0x8c,
            ])),
            Step::Input(Some(request(COMMAND_BATTERY).to_vec())),
            Step::Input(Some(reply(COMMAND_BATTERY, 97, STATE_BATTERY))),
        ]);
        let r = query(profile(), &io, &Cancellation::default()).unwrap();
        assert_eq!(
            (r.normalized_percent(), r.power_state),
            (97, PowerState::Discharging)
        );
        io.done();

        let io = Script::new(vec![
            Step::Drain,
            Step::Output(request(COMMAND_MODEL).to_vec()),
            Step::Input(Some(model_reply(MODEL_K98_PRO))),
            Step::Output(request(COMMAND_BATTERY).to_vec()),
            Step::Input(Some(reply(COMMAND_BATTERY, 100, STATE_CABLE))),
        ]);
        assert!(matches!(
            query(profile(), &io, &Cancellation::default()),
            Err(DeviceError::Unavailable(_))
        ));
        io.done();

        let io = Script::new(vec![]);
        let cancel = Cancellation::default();
        cancel.cancel();
        assert!(matches!(
            query(profile(), &io, &cancel),
            Err(DeviceError::Cancelled)
        ));
        // The cancelled call stops before any question or drain.
        io.done();
    }
    #[test]
    fn out_of_range_level_is_an_error_not_a_guess() {
        let io = Script::new(vec![
            Step::Drain,
            Step::Output(request(COMMAND_MODEL).to_vec()),
            Step::Input(Some(model_reply(MODEL_K98_PRO))),
            Step::Output(request(COMMAND_BATTERY).to_vec()),
            Step::Input(Some(reply(COMMAND_BATTERY, 101, STATE_BATTERY))),
        ]);
        assert!(matches!(
            query(profile(), &io, &Cancellation::default()),
            Err(DeviceError::Protocol(_))
        ));
        io.done();
    }
}
