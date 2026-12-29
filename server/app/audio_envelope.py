"""Versioned binary audio envelope (`SAAT` v1) for real-time audio framing.

Wire layout (byte-for-byte identical in Python, Kotlin, and TypeScript):
- [0..4): ASCII magic ``SAAT`` (0x53 0x41 0x41 0x54)
- [4]:    u8 protocolVersion (1)
- [5]:    u8 audioFormat (1 = 24kHz mono PCM16 LE, 2 = 16kHz mono PCM16 LE)
- [6]:    u8 narrationCategoryCode (1..9)
- [7]:    u8 expiryPolicyCode (1..5)
- [8..12):  u32 big-endian playbackGeneration
- [12..16): u32 big-endian sequenceNumber
- [16..20): u32 big-endian goalRevision
- [20..24): u32 big-endian sourceScreenVersion
- [24..26): u16 big-endian metaJsonLen (<= 512)
- [26 .. 26+metaJsonLen): UTF-8 compact JSON
    {"s":"<sessionId>","t":"<turnId>","n":"<narrationId>","a":"<actionId>"}
    (zero PII; empty strings omitted)
- [26+metaJsonLen .. end): raw PCM16 LE payload

Legacy fallback: frames without the ``SAAT`` magic decode with
``is_legacy_raw=True`` and ``protocol_version=0``. Malformed ``SAAT`` frames
return ``None`` (or raise ``ValueError`` in ``decode_audio_envelope_strict``).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
import json
import struct

AUDIO_ENVELOPE_MAGIC: bytes = b"SAAT"
AUDIO_FRAME_PROTOCOL_V1: int = 1
HEADER_SIZE: int = 26
MAX_META_JSON_BYTES: int = 512
_HEADER_STRUCT = struct.Struct(">4sBBBBIIIIH")
_MAX_U32: int = 0xFFFFFFFF


class AudioFormatCode(IntEnum):
    PCM_24K_MONO_S16LE = 1
    PCM_16K_MONO_S16LE = 2


class NarrationCategoryCode(IntEnum):
    INITIAL_ACKNOWLEDGMENT = 1
    ACTION_PROGRESS = 2
    ACTION_RESULT = 3
    GUIDE_INSTRUCTION = 4
    CLARIFICATION = 5
    ERROR_RECOVERY = 6
    SAFETY_WARNING = 7
    TASK_COMPLETION = 8
    USER_REQUESTED_REPEAT = 9


class ExpiryPolicyCode(IntEnum):
    ON_ACTION_COMPLETE = 1
    ON_SCREEN_CHANGE = 2
    ON_GOAL_CHANGE = 3
    ON_MODE_CHANGE = 4
    NEVER = 5


@dataclass(frozen=True)
class AudioEnvelope:
    protocol_version: int
    session_id: str
    turn_id: str
    narration_id: str
    action_id: str
    goal_revision: int
    source_screen_version: int
    playback_generation: int
    sequence_number: int
    narration_category: NarrationCategoryCode
    audio_format: AudioFormatCode
    expiry_policy: ExpiryPolicyCode
    pcm: bytes
    is_legacy_raw: bool = False


def pcm_duration_ms(
    byte_len: int,
    sample_rate: int = 24000,
    channels: int = 1,
    bytes_per_sample: int = 2,
) -> float:
    """Compute duration in milliseconds for raw PCM bytes.

    Example: 48000 bytes at 24 kHz mono PCM16 LE == 1000.0 ms.
    """
    if byte_len <= 0 or sample_rate <= 0 or channels <= 0 or bytes_per_sample <= 0:
        return 0.0
    return (byte_len / (sample_rate * channels * bytes_per_sample)) * 1000.0


def _check_u32(name: str, value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > _MAX_U32:
        raise ValueError(f"{name} must be an unsigned 32-bit integer")
    return value


def _build_meta_json_bytes(
    session_id: str,
    turn_id: str,
    narration_id: str,
    action_id: str,
) -> bytes:
    meta: dict[str, str] = {}
    if session_id:
        meta["s"] = session_id
    if turn_id:
        meta["t"] = turn_id
    if narration_id:
        meta["n"] = narration_id
    if action_id:
        meta["a"] = action_id
    raw = json.dumps(meta, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_META_JSON_BYTES:
        raise ValueError(
            f"metadata JSON exceeds maximum size ({len(raw)} > {MAX_META_JSON_BYTES})"
        )
    return raw


def encode_audio_envelope(
    envelope: AudioEnvelope | None = None,
    *,
    session_id: str = "",
    turn_id: str = "",
    narration_id: str = "",
    action_id: str = "",
    goal_revision: int = 0,
    source_screen_version: int = 0,
    playback_generation: int = 0,
    sequence_number: int = 0,
    narration_category: NarrationCategoryCode | int = NarrationCategoryCode.GUIDE_INSTRUCTION,
    audio_format: AudioFormatCode | int = AudioFormatCode.PCM_24K_MONO_S16LE,
    expiry_policy: ExpiryPolicyCode | int = ExpiryPolicyCode.ON_SCREEN_CHANGE,
    pcm: bytes = b"",
    protocol_version: int = AUDIO_FRAME_PROTOCOL_V1,
) -> bytes:
    """Encode an ``AudioEnvelope`` (or keyword fields) into a ``SAAT`` v1 frame."""
    if envelope is not None:
        protocol_version = envelope.protocol_version
        session_id = envelope.session_id
        turn_id = envelope.turn_id
        narration_id = envelope.narration_id
        action_id = envelope.action_id
        goal_revision = envelope.goal_revision
        source_screen_version = envelope.source_screen_version
        playback_generation = envelope.playback_generation
        sequence_number = envelope.sequence_number
        narration_category = envelope.narration_category
        audio_format = envelope.audio_format
        expiry_policy = envelope.expiry_policy
        pcm = envelope.pcm

    if protocol_version != AUDIO_FRAME_PROTOCOL_V1:
        raise ValueError(f"unsupported audio envelope protocol version: {protocol_version}")

    fmt_code = AudioFormatCode(int(audio_format))
    cat_code = NarrationCategoryCode(int(narration_category))
    exp_code = ExpiryPolicyCode(int(expiry_policy))

    gen = _check_u32("playback_generation", playback_generation)
    seq = _check_u32("sequence_number", sequence_number)
    goal_rev = _check_u32("goal_revision", goal_revision)
    screen_ver = _check_u32("source_screen_version", source_screen_version)

    meta_bytes = _build_meta_json_bytes(session_id, turn_id, narration_id, action_id)
    pcm_bytes = bytes(pcm)

    header = _HEADER_STRUCT.pack(
        AUDIO_ENVELOPE_MAGIC,
        AUDIO_FRAME_PROTOCOL_V1,
        int(fmt_code),
        int(cat_code),
        int(exp_code),
        gen,
        seq,
        goal_rev,
        screen_ver,
        len(meta_bytes),
    )
    return header + meta_bytes + pcm_bytes


def decode_audio_envelope_strict(frame: bytes | bytearray | memoryview) -> AudioEnvelope:
    """Decode a ``SAAT`` v1 binary frame or legacy raw PCM frame.

    Raises ``ValueError`` for malformed ``SAAT`` frames.
    """
    data = bytes(frame)
    if len(data) < 4 or data[:4] != AUDIO_ENVELOPE_MAGIC:
        return AudioEnvelope(
            protocol_version=0,
            session_id="",
            turn_id="",
            narration_id="",
            action_id="",
            goal_revision=0,
            source_screen_version=0,
            playback_generation=0,
            sequence_number=0,
            narration_category=NarrationCategoryCode.GUIDE_INSTRUCTION,
            audio_format=AudioFormatCode.PCM_24K_MONO_S16LE,
            expiry_policy=ExpiryPolicyCode.ON_SCREEN_CHANGE,
            pcm=data,
            is_legacy_raw=True,
        )

    if len(data) < HEADER_SIZE:
        raise ValueError(f"truncated SAAT header ({len(data)} < {HEADER_SIZE})")

    (
        _magic,
        protocol_version,
        raw_format,
        raw_category,
        raw_expiry,
        playback_generation,
        sequence_number,
        goal_revision,
        source_screen_version,
        meta_json_len,
    ) = _HEADER_STRUCT.unpack_from(data, 0)

    if protocol_version != AUDIO_FRAME_PROTOCOL_V1:
        raise ValueError(f"unsupported SAAT protocol version: {protocol_version}")

    try:
        audio_format = AudioFormatCode(raw_format)
    except ValueError as exc:
        raise ValueError(f"invalid audioFormat code: {raw_format}") from exc

    try:
        narration_category = NarrationCategoryCode(raw_category)
    except ValueError as exc:
        raise ValueError(f"invalid narrationCategory code: {raw_category}") from exc

    try:
        expiry_policy = ExpiryPolicyCode(raw_expiry)
    except ValueError as exc:
        raise ValueError(f"invalid expiryPolicy code: {raw_expiry}") from exc

    if meta_json_len > MAX_META_JSON_BYTES:
        raise ValueError(
            f"metaJsonLen exceeds limit ({meta_json_len} > {MAX_META_JSON_BYTES})"
        )

    meta_end = HEADER_SIZE + meta_json_len
    if meta_end > len(data):
        raise ValueError(f"truncated SAAT metadata ({len(data)} < {meta_end})")

    meta_bytes = data[HEADER_SIZE:meta_end]
    try:
        meta_str = meta_bytes.decode("utf-8", errors="strict")
        meta_obj = json.loads(meta_str)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid UTF-8 JSON metadata in SAAT frame") from exc

    if not isinstance(meta_obj, dict):
        raise ValueError("SAAT metadata JSON must be an object")

    def _get_str(key: str) -> str:
        val = meta_obj.get(key, "")
        if val is None:
            return ""
        if not isinstance(val, str):
            raise ValueError(f"SAAT metadata field '{key}' must be a string")
        return val

    return AudioEnvelope(
        protocol_version=protocol_version,
        session_id=_get_str("s"),
        turn_id=_get_str("t"),
        narration_id=_get_str("n"),
        action_id=_get_str("a"),
        goal_revision=goal_revision,
        source_screen_version=source_screen_version,
        playback_generation=playback_generation,
        sequence_number=sequence_number,
        narration_category=narration_category,
        audio_format=audio_format,
        expiry_policy=expiry_policy,
        pcm=data[meta_end:],
        is_legacy_raw=False,
    )


def decode_audio_envelope(frame: bytes | bytearray | memoryview) -> AudioEnvelope | None:
    """Decode a ``SAAT`` v1 binary frame or legacy raw PCM frame.

    Returns ``None`` if a ``SAAT``-prefixed frame is malformed.
    """
    try:
        return decode_audio_envelope_strict(frame)
    except ValueError:
        return None
