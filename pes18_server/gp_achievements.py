"""PES 2018 global in-game GP achievement bitmask & Konami GP reward table.

Binary-verified in PES2018.exe (PC x64 Patch 1.05.00 / Data Pack 4.00):
  - GPAchievementManager (vtable 0x142245c30):
    - Default bit-array length: 16 uint32 words (512 bits) @ 0x140dd1354
    - Bit indexing: word = ach_id >> 5, mask = 1 << (ach_id & 31) @ 0x140dd0e90 / 0x140dd1940
    - CMD_SET_GP_ACHIEVEMENT request key: ``new_achievement_bit_array`` (array of uint32) @ 0x1418d14f3
    - CMD_GET_GP_ACHIEVEMENT / CMD_SET_GP_ACHIEVEMENT response unpackers strictly require
      MessagePack POSITIVE_INTEGER (type == 2) @ 0x1419bd4a8 / 0x1418d19b8
  - GetAchievementGPReward(uint32 ach_id) @ 0x141b1ab30:
    - 502 entries (ach_id 0..501 = 0x000..0x1F5) at VA 0x1425c8f00 (stride 8: <II gp, title_msg_id)
"""

from __future__ import annotations

ACHIEVEMENT_WORD_COUNT = 16

# Exact 502-entry GP reward table extracted from PES2018.exe @ 0x1425c8f00 (sub_141b1ab30).
GP_ACHIEVEMENT_REWARDS: tuple[int, ...] = (
    80,   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,
   280,   280,   280,   280,   280,   280,   280,   160,   280,   280,   280,   160,   280,   280,   160,   280,
   280,   160,   160,   280,   280,   280,   280,   160,   160,   280,   280,   280,   280,   280,   280,   280,
   160,   160,   160,   160,   280,   280,   280,   280,   280,   280,   160,   160,   160,   280,   280,   280,
   280,   280,    80,    80,   160,   280,    80,    80,   160,    80,    80,    80,    80,   160,    80,    80,
   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,
   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,   160,
   160,   280,   160,   400,   400,   400,   400,   400,   400,   400,   400,   400,   400,   400,   400,   400,
   160,   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,
   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,   280,   600,   280,   280,   280,   280,
   280,   280,   280,   600,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,
    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,
    80,   400,    80,   280,   280,    80,   160,   160,   160,   280,   280,   280,   160,   160,    80,   160,
    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,   160,   160,   160,
   160,   280,   280,   400,   600,    80,   160,   160,   280,   280,   280,   400,   600,   160,   160,   160,
   600,   280,   400,   600,  1000,  1600,  2400,  3000,  4000,   160,   600,   280,   400,   600,  1000,  1600,
  2400,  3000,  4000,    80,    80,   280,    80,   280,   400,   160,   280,   280,   280,   600,  1600,   160,
   280,   280,   280,   600,  1600,   280,   280,   400,   400,   400,   400,   400,  1000,   400,   400,   400,
   400,   400,   400,   400,   400,   400,   280,   280,   280,   400,  4000,   400,   280,   280,   400,   280,
   280,   400,    80,   280,   280,   600,   280,   600,  2400,   600,   600,   600,   600,   160,   600,   600,
   600,   600,   600,   400,  1600,  1000,   600,   400,   280,   600,  2400,  2400,  1600,  1000,  1000,  1000,
  3000,  3000,  2400,  4000,  2400,  1600,   600,  4000,  3000,  2400,  2400,  2400,  2400,  2400,  1600,  1600,
   600,  1000,  1000,  1000,  1000,  1000,  2400,  1000,  1000,  4000,  1000,  1000,  1000,  1600,  4000,  4000,
  1600,  1000,  1600, 20000,   600,  2400,  2400,  2400,  2400,  2400,  2400,  2400,   600,   600,  1000,   600,
  1000,  1000,  1000,  1000,  2400,  1600,  3000,  2400,  2400,  4000,  1600,  2400,  3000,   600,   600,    80,
    80,    80,   160,   280,   280,   280,    80,  1600, 20000,  1600,  1600,  1600,    80,    80,    80,    80,
    80,   280,    80,   400,   280,   160,    80,   160,   160,   400,   400,   400,    80,    80,    80,    80,
    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,    80,
    80,   600,   600,   600,   600,   600,   600,   600,   600,   600,  1000,  1000,  1000,  1000,  1000,  1000,
  1000,  1000,  1000,  1000,  1000,  1000,  1000,  1000,  1000,  1000,  1000,  1000,  1000,  1000,  1000,   600,
   600,   600,   600,   600,   600,   600,   600,   600,   600,   600,   600,   600,   600,   600,   600,   600,
   600,   600,   600,   600,   600,   600,
)


def normalize_achievement_bits(
    bits: list[int] | tuple[int, ...] | None,
    *,
    min_words: int = ACHIEVEMENT_WORD_COUNT,
) -> list[int]:
    """Return a list of non-negative uint32 words padded to at least ``min_words``."""
    out = [int(x) & 0xFFFFFFFF for x in (bits or ())]
    if len(out) < min_words:
        out.extend([0] * (min_words - len(out)))
    return out


def count_unlocked_bits(bits: list[int] | tuple[int, ...] | None) -> int:
    """Count total set achievement bits across all uint32 words."""
    return sum((int(w) & 0xFFFFFFFF).bit_count() for w in (bits or ()))


def reward_for_achievement(ach_id: int) -> int:
    """Return Konami GP reward for ``ach_id`` (0 if out of 0..501 table range)."""
    if 0 <= ach_id < len(GP_ACHIEVEMENT_REWARDS):
        return GP_ACHIEVEMENT_REWARDS[ach_id]
    return 0


def diff_new_achievements(
    existing_bits: list[int] | tuple[int, ...] | None,
    incoming_bits: list[int] | tuple[int, ...] | None,
) -> tuple[list[int], list[int], int]:
    """Merge ``incoming_bits`` into ``existing_bits`` and compute newly unlocked IDs & GP.

    Returns ``(merged_bits, newly_unlocked_ids, total_reward_gp)``.
    Re-submitting already set bits yields an empty ``newly_unlocked_ids`` and ``0`` GP.
    """
    word_count = max(
        ACHIEVEMENT_WORD_COUNT,
        len(existing_bits or ()),
        len(incoming_bits or ()),
    )
    prev = normalize_achievement_bits(existing_bits, min_words=word_count)
    inc = normalize_achievement_bits(incoming_bits, min_words=word_count)
    merged: list[int] = []
    unlocked: list[int] = []
    reward_gp = 0
    for word_idx in range(word_count):
        old_w = prev[word_idx]
        new_w = inc[word_idx] & ~old_w
        merged.append((old_w | inc[word_idx]) & 0xFFFFFFFF)
        while new_w:
            lsb = new_w & -new_w
            bit_id = (word_idx << 5) + (lsb.bit_length() - 1)
            unlocked.append(bit_id)
            reward_gp += reward_for_achievement(bit_id)
            new_w ^= lsb
    return merged, unlocked, reward_gp
