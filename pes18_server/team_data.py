"""Official PES 2018 (Data Pack 4.00) team class & Online Divisions point catalog.

Extracted from PES 2018 Data Pack 4.00 Team.bin / Player.bin / PlayerAssignment.bin
so CMD_GET_GAME_TEAM_LIST serves authentic TEAM_A..TEAM_E classes and division_point
values without requiring external game files at runtime.
"""

from __future__ import annotations

# (team_id, team_class, division_point) for all 478 PES 2018 Data Pack 4.00 teams
GAME_TEAMS: tuple[tuple[int, str, int], ...] = (
    (1, 'TEAM_C', 580), (2, 'TEAM_C', 600), (3, 'TEAM_B', 550), (4, 'TEAM_C', 560),
    (5, 'TEAM_A', 440), (6, 'TEAM_A', 400), (7, 'TEAM_A', 350), (8, 'TEAM_A', 320),
    (9, 'TEAM_A', 360), (10, 'TEAM_A', 420), (11, 'TEAM_B', 510), (12, 'TEAM_A', 410),
    (13, 'TEAM_C', 620), (14, 'TEAM_A', 380), (15, 'TEAM_B', 470), (16, 'TEAM_B', 520),
    (17, 'TEAM_C', 580), (19, 'TEAM_B', 520), (20, 'TEAM_B', 540), (21, 'TEAM_B', 490),
    (22, 'TEAM_C', 590), (23, 'TEAM_C', 640), (24, 'TEAM_B', 490), (26, 'TEAM_C', 580),
    (27, 'TEAM_D', 680), (28, 'TEAM_C', 580), (29, 'TEAM_B', 510), (30, 'TEAM_C', 560),
    (31, 'TEAM_C', 600), (32, 'TEAM_B', 530), (33, 'TEAM_C', 640), (34, 'TEAM_C', 620),
    (35, 'TEAM_B', 530), (36, 'TEAM_C', 590), (37, 'TEAM_D', 700), (38, 'TEAM_B', 490),
    (39, 'TEAM_C', 560), (40, 'TEAM_C', 550), (41, 'TEAM_D', 670), (42, 'TEAM_C', 620),
    (43, 'TEAM_D', 720), (44, 'TEAM_B', 500), (45, 'TEAM_A', 340), (46, 'TEAM_D', 660),
    (47, 'TEAM_A', 420), (48, 'TEAM_C', 570), (49, 'TEAM_A', 440), (50, 'TEAM_A', 380),
    (51, 'TEAM_B', 530), (52, 'TEAM_C', 550), (53, 'TEAM_C', 560), (54, 'TEAM_C', 600),
    (55, 'TEAM_C', 600), (56, 'TEAM_D', 650), (57, 'TEAM_D', 650), (100, 'TEAM_A', 350),
    (101, 'TEAM_A', 400), (102, 'TEAM_A', 380), (103, 'TEAM_B', 490), (104, 'TEAM_C', 610),
    (105, 'TEAM_B', 540), (106, 'TEAM_C', 570), (107, 'TEAM_C', 580), (108, 'TEAM_A', 370),
    (109, 'TEAM_A', 360), (110, 'TEAM_B', 540), (111, 'TEAM_B', 540), (112, 'TEAM_A', 410),
    (113, 'TEAM_B', 470), (114, 'TEAM_A', 310), (115, 'TEAM_B', 480), (116, 'TEAM_B', 540),
    (117, 'TEAM_B', 530), (118, 'TEAM_C', 560), (119, 'TEAM_B', 510), (120, 'TEAM_A', 330),
    (121, 'TEAM_B', 490), (122, 'TEAM_B', 510), (123, 'TEAM_C', 630), (124, 'TEAM_B', 530),
    (125, 'TEAM_A', 440), (126, 'TEAM_A', 390), (130, 'TEAM_B', 510), (133, 'TEAM_C', 550),
    (134, 'TEAM_C', 640), (135, 'TEAM_B', 530), (136, 'TEAM_C', 620), (137, 'TEAM_C', 580),
    (138, 'TEAM_B', 480), (139, 'TEAM_B', 500), (140, 'TEAM_E', 750), (172, 'TEAM_A', 390),
    (173, 'TEAM_A', 370), (174, 'TEAM_C', 590), (177, 'TEAM_B', 470), (178, 'TEAM_C', 620),
    (179, 'TEAM_A', 450), (180, 'TEAM_E', 730), (181, 'TEAM_B', 500), (182, 'TEAM_D', 690),
    (184, 'TEAM_B', 470), (186, 'TEAM_C', 580), (187, 'TEAM_D', 720), (188, 'TEAM_C', 560),
    (190, 'TEAM_B', 540), (191, 'TEAM_B', 470), (192, 'TEAM_B', 510), (193, 'TEAM_B', 460),
    (194, 'TEAM_A', 440), (195, 'TEAM_B', 540), (196, 'TEAM_B', 540), (197, 'TEAM_B', 520),
    (198, 'TEAM_D', 670), (199, 'TEAM_D', 690), (200, 'TEAM_E', 730), (201, 'TEAM_C', 630),
    (202, 'TEAM_D', 690), (204, 'TEAM_B', 530), (205, 'TEAM_C', 620), (207, 'TEAM_B', 500),
    (208, 'TEAM_D', 650), (209, 'TEAM_E', 740), (210, 'TEAM_E', 790), (211, 'TEAM_C', 560),
    (213, 'TEAM_C', 560), (215, 'TEAM_C', 570), (216, 'TEAM_C', 550), (217, 'TEAM_B', 520),
    (218, 'TEAM_C', 590), (219, 'TEAM_E', 760), (221, 'TEAM_C', 580), (234, 'TEAM_C', 550),
    (235, 'TEAM_D', 690), (238, 'TEAM_D', 700), (240, 'TEAM_C', 570), (242, 'TEAM_C', 610),
    (243, 'TEAM_D', 650), (244, 'TEAM_D', 670), (245, 'TEAM_C', 610), (246, 'TEAM_D', 700),
    (248, 'TEAM_D', 670), (250, 'TEAM_D', 640), (251, 'TEAM_C', 610), (252, 'TEAM_D', 640),
    (255, 'TEAM_D', 690), (256, 'TEAM_C', 620), (258, 'TEAM_B', 470), (259, 'TEAM_C', 570),
    (260, 'TEAM_C', 550), (263, 'TEAM_C', 630), (265, 'TEAM_B', 470), (266, 'TEAM_D', 670),
    (267, 'TEAM_B', 520), (268, 'TEAM_D', 720), (269, 'TEAM_D', 660), (270, 'TEAM_C', 580),
    (273, 'TEAM_B', 490), (274, 'TEAM_C', 570), (317, 'TEAM_E', 730), (319, 'TEAM_D', 690),
    (320, 'TEAM_C', 600), (323, 'TEAM_B', 500), (327, 'TEAM_A', 420), (328, 'TEAM_E', 750),
    (331, 'TEAM_E', 740), (333, 'TEAM_B', 540), (336, 'TEAM_C', 610), (344, 'TEAM_D', 650),
    (349, 'TEAM_D', 670), (351, 'TEAM_D', 670), (355, 'TEAM_E', 810), (357, 'TEAM_D', 640),
    (359, 'TEAM_D', 710), (362, 'TEAM_C', 580), (363, 'TEAM_C', 590), (364, 'TEAM_B', 540),
    (366, 'TEAM_C', 590), (368, 'TEAM_D', 690), (370, 'TEAM_C', 610), (377, 'TEAM_B', 540),
    (378, 'TEAM_B', 550), (379, 'TEAM_C', 610), (382, 'TEAM_B', 500), (383, 'TEAM_C', 620),
    (386, 'TEAM_D', 670), (387, 'TEAM_D', 670), (388, 'TEAM_C', 630), (389, 'TEAM_C', 610),
    (391, 'TEAM_C', 620), (394, 'TEAM_C', 590), (395, 'TEAM_B', 540), (396, 'TEAM_C', 630),
    (398, 'TEAM_B', 530), (399, 'TEAM_B', 520), (403, 'TEAM_C', 600), (405, 'TEAM_C', 610),
    (406, 'TEAM_E', 740), (407, 'TEAM_E', 740), (413, 'TEAM_D', 700), (414, 'TEAM_D', 660),
    (415, 'TEAM_D', 710), (416, 'TEAM_D', 710), (418, 'TEAM_B', 510), (420, 'TEAM_C', 640),
    (1010, 'TEAM_E', 750), (1011, 'TEAM_E', 790), (1012, 'TEAM_E', 810), (1013, 'TEAM_E', 790),
    (1015, 'TEAM_E', 790), (1022, 'TEAM_E', 830), (1026, 'TEAM_E', 800), (1031, 'TEAM_E', 770),
    (1032, 'TEAM_D', 710), (1040, 'TEAM_B', 530), (1044, 'TEAM_C', 620), (1051, 'TEAM_C', 570),
    (1058, 'TEAM_B', 530), (1059, 'TEAM_C', 580), (1067, 'TEAM_C', 630), (1083, 'TEAM_D', 710),
    (1113, 'TEAM_D', 720), (1128, 'TEAM_D', 710), (1129, 'TEAM_C', 600), (1141, 'TEAM_D', 680),
    (1164, 'TEAM_D', 660), (1165, 'TEAM_D', 670), (1170, 'TEAM_B', 550), (1175, 'TEAM_B', 540),
    (1184, 'TEAM_D', 670), (1196, 'TEAM_C', 630), (1203, 'TEAM_C', 610), (1207, 'TEAM_C', 590),
    (1212, 'TEAM_C', 560), (1216, 'TEAM_C', 630), (1217, 'TEAM_C', 610), (1218, 'TEAM_B', 550),
    (1232, 'TEAM_C', 580), (1236, 'TEAM_D', 650), (1237, 'TEAM_C', 560), (1238, 'TEAM_C', 600),
    (1239, 'TEAM_D', 640), (1240, 'TEAM_C', 580), (1241, 'TEAM_D', 670), (1242, 'TEAM_C', 570),
    (1243, 'TEAM_C', 590), (1244, 'TEAM_D', 640), (1245, 'TEAM_C', 590), (1246, 'TEAM_D', 650),
    (1247, 'TEAM_C', 580), (1248, 'TEAM_B', 540), (1249, 'TEAM_E', 730), (1250, 'TEAM_C', 590),
    (1252, 'TEAM_B', 550), (1254, 'TEAM_E', 760), (1255, 'TEAM_D', 650), (1256, 'TEAM_C', 600),
    (1258, 'TEAM_D', 690), (1327, 'TEAM_D', 690), (1328, 'TEAM_C', 560), (1329, 'TEAM_D', 690),
    (1330, 'TEAM_D', 660), (1362, 'TEAM_D', 700), (1363, 'TEAM_C', 590), (1386, 'TEAM_D', 710),
    (1528, 'TEAM_D', 690), (1550, 'TEAM_B', 520), (1588, 'TEAM_D', 720), (1589, 'TEAM_C', 600),
    (1600, 'TEAM_D', 710), (1602, 'TEAM_D', 720), (1702, 'TEAM_D', 710), (1706, 'TEAM_C', 600),
    (1760, 'TEAM_D', 650), (1765, 'TEAM_D', 650), (1804, 'TEAM_C', 630), (1909, 'TEAM_B', 530),
    (1910, 'TEAM_E', 750), (1919, 'TEAM_C', 590), (1920, 'TEAM_E', 770), (1921, 'TEAM_D', 650),
    (1922, 'TEAM_C', 620), (1923, 'TEAM_C', 590), (1924, 'TEAM_C', 620), (1925, 'TEAM_C', 620),
    (1926, 'TEAM_C', 620), (1927, 'TEAM_D', 660), (1929, 'TEAM_C', 600), (1930, 'TEAM_D', 680),
    (1931, 'TEAM_D', 660), (1936, 'TEAM_C', 630), (1937, 'TEAM_D', 640), (1950, 'TEAM_C', 600),
    (1973, 'TEAM_C', 630), (1974, 'TEAM_C', 590), (1976, 'TEAM_D', 690), (1978, 'TEAM_D', 710),
    (1979, 'TEAM_D', 660), (1981, 'TEAM_D', 680), (2187, 'TEAM_C', 630), (2188, 'TEAM_D', 640),
    (2191, 'TEAM_D', 640), (2192, 'TEAM_D', 690), (2193, 'TEAM_C', 620), (2208, 'TEAM_E', 760),
    (2209, 'TEAM_C', 600), (2216, 'TEAM_D', 720), (2245, 'TEAM_E', 740), (2287, 'TEAM_D', 710),
    (2293, 'TEAM_E', 750), (2297, 'TEAM_E', 760), (2298, 'TEAM_E', 730), (2300, 'TEAM_D', 710),
    (2301, 'TEAM_D', 690), (2344, 'TEAM_E', 840), (2345, 'TEAM_E', 750), (2346, 'TEAM_E', 740),
    (2347, 'TEAM_D', 710), (2348, 'TEAM_E', 740), (2349, 'TEAM_D', 720), (2350, 'TEAM_E', 780),
    (2351, 'TEAM_D', 700), (2352, 'TEAM_D', 710), (2353, 'TEAM_D', 690), (2354, 'TEAM_E', 730),
    (2355, 'TEAM_E', 770), (2356, 'TEAM_D', 730), (2357, 'TEAM_D', 710), (2360, 'TEAM_D', 670),
    (2369, 'TEAM_E', 730), (2377, 'TEAM_D', 720), (2382, 'TEAM_D', 650), (2383, 'TEAM_D', 720),
    (2385, 'TEAM_D', 690), (2388, 'TEAM_D', 710), (2393, 'TEAM_D', 690), (2398, 'TEAM_D', 720),
    (2399, 'TEAM_D', 690), (2400, 'TEAM_E', 730), (2401, 'TEAM_D', 720), (2402, 'TEAM_D', 700),
    (2403, 'TEAM_D', 670), (2404, 'TEAM_D', 700), (2405, 'TEAM_E', 730), (2406, 'TEAM_D', 720),
    (2407, 'TEAM_E', 750), (2408, 'TEAM_E', 740), (2409, 'TEAM_E', 740), (2451, 'TEAM_D', 690),
    (2452, 'TEAM_D', 690), (2453, 'TEAM_D', 670), (2465, 'TEAM_D', 640), (2469, 'TEAM_E', 740),
    (2473, 'TEAM_D', 690), (2478, 'TEAM_D', 700), (2480, 'TEAM_D', 680), (2481, 'TEAM_D', 680),
    (2483, 'TEAM_D', 680), (2484, 'TEAM_D', 720), (2486, 'TEAM_D', 720), (2488, 'TEAM_E', 740),
    (2490, 'TEAM_E', 730), (2491, 'TEAM_E', 760), (2493, 'TEAM_E', 730), (2494, 'TEAM_E', 730),
    (2496, 'TEAM_D', 680), (2497, 'TEAM_D', 710), (2498, 'TEAM_D', 700), (2499, 'TEAM_E', 730),
    (2501, 'TEAM_D', 720), (2514, 'TEAM_E', 730), (2536, 'TEAM_C', 610), (2538, 'TEAM_C', 630),
    (2540, 'TEAM_D', 690), (2541, 'TEAM_D', 680), (2542, 'TEAM_D', 710), (2543, 'TEAM_D', 670),
    (2545, 'TEAM_E', 740), (2547, 'TEAM_D', 720), (2548, 'TEAM_D', 700), (2551, 'TEAM_D', 690),
    (2610, 'TEAM_C', 610), (2611, 'TEAM_E', 760), (2612, 'TEAM_D', 710), (2614, 'TEAM_D', 680),
    (2615, 'TEAM_D', 640), (2689, 'TEAM_D', 700), (2690, 'TEAM_D', 690), (2691, 'TEAM_E', 730),
    (2692, 'TEAM_E', 730), (2693, 'TEAM_E', 730), (2694, 'TEAM_D', 710), (2695, 'TEAM_D', 700),
    (2696, 'TEAM_E', 750), (2697, 'TEAM_D', 720), (2698, 'TEAM_D', 670), (2703, 'TEAM_A', 300),
    (2704, 'TEAM_A', 350), (2708, 'TEAM_E', 780), (2714, 'TEAM_D', 700), (2719, 'TEAM_D', 640),
    (2722, 'TEAM_D', 640), (2729, 'TEAM_D', 650), (4000, 'TEAM_E', 730), (4001, 'TEAM_E', 730),
    (4002, 'TEAM_D', 720), (4003, 'TEAM_D', 680), (4004, 'TEAM_D', 700), (4005, 'TEAM_D', 710),
    (4013, 'TEAM_D', 720), (4020, 'TEAM_E', 750), (4021, 'TEAM_E', 750), (4022, 'TEAM_E', 740),
    (4025, 'TEAM_E', 750), (4031, 'TEAM_D', 720), (4032, 'TEAM_D', 680), (4033, 'TEAM_D', 730),
    (4034, 'TEAM_D', 710), (4035, 'TEAM_D', 710), (4036, 'TEAM_E', 730), (4037, 'TEAM_E', 730),
    (4038, 'TEAM_D', 720), (4039, 'TEAM_D', 720), (4040, 'TEAM_E', 750), (4041, 'TEAM_D', 700),
    (4042, 'TEAM_D', 710), (4043, 'TEAM_E', 730), (4044, 'TEAM_E', 730), (4045, 'TEAM_D', 710),
    (4046, 'TEAM_D', 710), (4071, 'TEAM_C', 580), (4075, 'TEAM_D', 700), (4085, 'TEAM_D', 680),
    (4090, 'TEAM_E', 770), (4108, 'TEAM_D', 680), (4123, 'TEAM_C', 570), (4141, 'TEAM_D', 700),
    (4145, 'TEAM_B', 550), (4146, 'TEAM_C', 550), (4147, 'TEAM_D', 690), (4180, 'TEAM_C', 620),
    (4192, 'TEAM_D', 710), (4194, 'TEAM_D', 660), (4200, 'TEAM_C', 600), (4202, 'TEAM_E', 750),
    (4210, 'TEAM_D', 700), (4211, 'TEAM_D', 720), (4213, 'TEAM_C', 610), (4220, 'TEAM_D', 700),
    (4229, 'TEAM_E', 760), (4230, 'TEAM_D', 700), (4232, 'TEAM_C', 590), (4234, 'TEAM_D', 670),
    (4240, 'TEAM_E', 750), (4244, 'TEAM_D', 700), (4252, 'TEAM_D', 670), (4260, 'TEAM_D', 650),
    (4272, 'TEAM_C', 570), (4288, 'TEAM_D', 650), (4298, 'TEAM_D', 680), (4302, 'TEAM_D', 710),
    (4308, 'TEAM_D', 660), (4314, 'TEAM_D', 730), (4320, 'TEAM_D', 720), (4321, 'TEAM_E', 740),
    (4323, 'TEAM_D', 670), (4910, 'TEAM_D', 660), (4923, 'TEAM_C', 600), (4929, 'TEAM_D', 720),
    (4971, 'TEAM_E', 850), (4996, 'TEAM_D', 710), (4999, 'TEAM_E', 780), (5010, 'TEAM_B', 460),
    (5016, 'TEAM_D', 670), (5046, 'TEAM_D', 660), (5060, 'TEAM_E', 740), (5100, 'TEAM_E', 740),
    (5129, 'TEAM_E', 850), (5189, 'TEAM_C', 640),
)

_TEAM_MAP: dict[int, tuple[str, int]] = {tid: (tc, pts) for tid, tc, pts in GAME_TEAMS}
_PACKED_CACHE: dict[str, tuple[bytes, ...]] = {}


def get_team_info(team_id: int) -> tuple[str, int]:
    """Return (team_class, division_point) for `team_id`."""
    return _TEAM_MAP.get(int(team_id), ("TEAM_C", 500))


def list_game_teams(team_class: str = "TEAM_NONE") -> list[tuple[int, str, int]]:
    """Return teams matching `team_class` (or all teams for TEAM_NONE / TEAM_SAME / empty)."""
    tc = (team_class or "").upper()
    if not tc or tc in ("TEAM_NONE", "TEAM_SAME", "NONE", "ALL", "NOTIMPLEMENT"):
        return list(GAME_TEAMS)
    return [entry for entry in GAME_TEAMS if entry[1] == tc]


def list_packed_game_teams(team_class: str = "TEAM_NONE") -> list[bytes]:
    """Return cached msgpack-encoded CMD_GET_GAME_TEAM_LIST entries (zero per-call churn)."""
    from .msgpack_codec import packb

    tc = (team_class or "").upper()
    key = "ALL" if (not tc or tc in ("TEAM_NONE", "TEAM_SAME", "NONE", "ALL", "NOTIMPLEMENT")) else tc
    cached = _PACKED_CACHE.get(key)
    if cached is None:
        items = GAME_TEAMS if key == "ALL" else [e for e in GAME_TEAMS if e[1] == key]
        cached = tuple(
            packb({"team_id": tid, "team_class": tcls, "division_point": pts})
            for tid, tcls, pts in items
        )
        if key in ("ALL", "TEAM_A", "TEAM_B", "TEAM_C", "TEAM_D", "TEAM_E"):
            _PACKED_CACHE[key] = cached
    return list(cached)
