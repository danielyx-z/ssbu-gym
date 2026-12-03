# SSBU state reference

Generated from the code by `python tools/gen_state_docs.py`; do not edit by hand.
`python tools/gen_state_docs.py --check` exits 1 when this file is stale.

## Top-level state keys

| key | meaning |
| --- | --- |
| obs | float32 vector (112): your fighter first, then the opponent; see env.gym_obs.FEATURE_NAMES |
| self | your fighter: dict of FIGHTER fields, including your own controller input |
| opponent | the other fighter: dict of FIGHTER fields, but without the controller fields (buttons, stick_x, stick_y, cstick_x, cstick_y, trigger): those are self-only |
| frame | game frame counter |
| stage_id | the game's stage id |
| stage | dict: name, floor_y, ledge_x, ledge_y, spawn_x, platforms, hazards (see stages.py) |
| blast | blast zones (left, right, top, bottom) |
| side | 0 or 1: which player you are (positions are world coordinates, not mirrored) |
| frame_skip | game frames per decision (2) |
| projectiles | weapons and items on the stage, nearest first (at most 32): PROJECTILE dicts |
| score | this game so far, from your side: dealt, taken, kos, deaths, score (the tiebreak: dealt - taken + 500 * (kos - deaths)), stocks_left, percent |
| step | decisions taken so far in this game |
| max_steps | decisions on the game clock (9000 = 5 minutes; None: no limit) |
| time_left | decisions left on the game clock: max_steps - step (None: no limit) |

## Fighter fields

Fields of `state["self"]` and `state["opponent"]` (the opponent has no controller fields).

| field | meaning |
| --- | --- |
| entry_id | player slot 0..7 |
| kind | fighter kind (Mario = 0, Donkey Kong = 1) |
| stock | the game's raw stock field: NOT a reliable count (reads -1, 0 or the configured count); use stocks_left |
| damage | damage percent shown on the HUD |
| x | world position x |
| y | world position y |
| facing | facing direction (+1 right / -1 left) |
| action_state | fighter status kind; ids below 480 mean the same for every character (39 jab, 478 up-B, 28 shield, 118 ledge...), 480 and up are the character's own |
| action_frame | frames into the current action |
| on_ground | 1 when standing on a surface |
| is_actionable | 1 when the game's transition terms allow an action |
| jumps_left | air jumps remaining |
| vx | velocity x (derived from position) |
| vy | velocity y (derived from position) |
| dist_to_blast | closest distance to any blast zone |
| dx | opponent x - self x |
| dy | opponent y - self y |
| facing_rel | +1 opponent in front, -1 behind, 0 unknown |
| is_cpu | 1 when the record says CPU (record+0x92) |
| is_on_rebirth | 1 while on the revival platform (record+0x38C) |
| shield | 1 while in a GUARD status (v1, derived) |
| shield_size | unused, always 0: use shield_hp |
| is_enable_cancel | CancelModule::is_enable_cancel (module+0x1C) |
| hitstun | 1 while in a DAMAGE reaction status (derived) |
| buttons | state['self'] only: raw ControlModule button bitmask |
| stick_x | state['self'] only: left stick x [-1, 1] |
| stick_y | state['self'] only: left stick y [-1, 1] |
| trigger | state['self'] only: analog trigger/shoulder value [0, 1] |
| cstick_x | state['self'] only: C-stick x [-1, 1] |
| cstick_y | state['self'] only: C-stick y [-1, 1] |
| raw_flags | bit i = field i was readable this frame |
| pad | padding |
| character | internal fighter name ('donkey', 'cloud', 'robot'...): the match's, else from the game's kind |
| status_name | the game's name of action_state ('attack', 'special_hi', 'cliff_catch', 'super_lift_wait') |
| status_group | character-independent group of action_state (kinds.STATUS_GROUPS: 'special_hi', 'shield', 'ledge'...) |
| hitboxes | the fighter's live attack hitboxes: HITBOX dicts in world coordinates (empty when not attacking) |
| hitlag | hitlag (freeze) frames left after a hit landed or was taken |
| motion | animation name ('attack_11', 'special_hi'...) or its Hash40 in hex when uncommon; '' unknown |
| motion_frame | frame of the animation |
| motion_end | last frame of the animation (-1 unknown): motion_end - motion_frame is what is left |
| shield_hp | shield health now (shield_max when full; drains while shielding and on hits) |
| shield_max | full shield health (50) |
| hitstun_frames | frames of hitstun left after being hit (0 when not in hitstun) |
| hit_status | 0 normal, 1 invincible (attacks connect, no damage), 2 intangible (attacks pass through), 3 off (KO) |
| ledge_grabs | ledge grabs since last on the ground |
| resources | dict of the character's stored resources: donkey punch_charge (0..110), samus charge_shot (0..112), sheik needles (0..6), robot laser_energy and booster_fuel (160 full), cloud limit_gauge; empty for other characters |
| stocks_left | stocks this fighter has left in the game (3 at the start; counted by the arena from deaths: use this, not 'stock') |

## Projectile fields

Entries of `state["projectiles"]`, nearest first.

| field | meaning |
| --- | --- |
| pool | 1 weapon, 2 enemy, 3 stage object, 4 item |
| category | 'weapon' (fireball, charge shot, arrow, held props like ganon_sword), 'item' (Link's bomb, Diddy's peanut...), 'enemy' or 'stage' |
| kind | the game's weapon/item kind number |
| name | the game's name for it (mario_fireball, samus_cshot, robot_gyro, linkbomb...); weapon_<n>/item_<n> if not in the table |
| owner | 'self', 'opponent' or 'none' (stage objects, ordinary items) |
| owner_source | how the owner is known: 'game' (the weapon says so), 'character' (only that fighter makes this kind), 'nearest' (mirror match: the fighter it appeared next to) or 'none' |
| x | world x |
| y | world y |
| dx | x minus your x |
| dy | y minus your y |
| vx | x velocity per game frame (from the last two decisions) |
| vy | y velocity per game frame |
| age | game frames since first seen |
| status | the object's status kind |
| hitboxes | live hitboxes: HITBOX dicts (empty when none is live) |

## Hitbox fields

Entries of a fighter's or projectile's `hitboxes` list.

| field | meaning |
| --- | --- |
| id | hitbox slot (0..7) in the attack |
| x | world x of the hitbox centre |
| y | world y of the hitbox centre |
| damage | base damage of the hitbox (the game applies multipliers) |
| size | radius in world units |
| angle | knockback angle (361 = the game's 'Sakurai' angle) |
| kbg | knockback growth |
| fkb | fixed knockback |
| bkb | base knockback |

## Observation (`state["obs"]`, 112 values)

The ego fighter is first, then the opponent: `p1_*` is 56 values, `p2_*` the next 56.
`normalize=False` (the default used by `duel.ego_state`) keeps the raw values; the
divisor column is what `normalize=True` divides by. One-hots and family flags are already 0/1.

| index | name | divisor | meaning |
| --- | --- | --- | --- |
| 0 | p1_x | 100 | fighter field `x` |
| 1 | p1_y | 100 | fighter field `y` |
| 2 | p1_vx | 50 | fighter field `vx` (units/second) |
| 3 | p1_vy | 50 | fighter field `vy` (units/second) |
| 4 | p1_damage | 100 | fighter field `damage` |
| 5 | p1_facing | 1 | fighter field `facing` |
| 6 | p1_on_ground | 1 | fighter field `on_ground` |
| 7 | p1_is_actionable | 1 | fighter field `is_actionable` |
| 8 | p1_jumps_left | 2 | fighter field `jumps_left` |
| 9 | p1_action_frame | 60 | fighter field `action_frame` |
| 10 | p1_shield | 1 | fighter field `shield` |
| 11 | p1_dist_to_blast | 300 | fighter field `dist_to_blast` |
| 12 | p1_hitstun | 1 | fighter field `hitstun` |
| 13 | p1_is_on_rebirth | 1 | fighter field `is_on_rebirth` |
| 14 | p1_action_WAIT | - | one-hot: WAIT (id 0) |
| 15 | p1_action_DASH | - | one-hot: DASH (id 3) |
| 16 | p1_action_S7 | - | one-hot: S7 (id 7) |
| 17 | p1_action_JUMP_SQUAT | - | one-hot: JUMP_SQUAT (id 10) |
| 18 | p1_action_JUMP | - | one-hot: JUMP (id 11) |
| 19 | p1_action_JUMP_AERIAL | - | one-hot: JUMP_AERIAL (id 12) |
| 20 | p1_action_FALL | - | one-hot: FALL (id 14) |
| 21 | p1_action_HELPLESS_FALL | - | one-hot: HELPLESS_FALL (id 16) |
| 22 | p1_action_LANDING | - | one-hot: LANDING (id 22) |
| 23 | p1_action_LANDING_AIR | - | one-hot: LANDING_AIR (id 24) |
| 24 | p1_action_GUARD_ON | - | one-hot: GUARD_ON (id 27) |
| 25 | p1_action_GUARD | - | one-hot: GUARD (id 28) |
| 26 | p1_action_S32 | - | one-hot: S32 (id 32) |
| 27 | p1_action_S33 | - | one-hot: S33 (id 33) |
| 28 | p1_action_ESCAPE_AIR | - | one-hot: ESCAPE_AIR (id 34) |
| 29 | p1_action_ATTACK_JAB | - | one-hot: ATTACK_JAB (id 39) |
| 30 | p1_action_S41 | - | one-hot: S41 (id 41) |
| 31 | p1_action_S43 | - | one-hot: S43 (id 43) |
| 32 | p1_action_S44 | - | one-hot: S44 (id 44) |
| 33 | p1_action_ATTACK_AIR | - | one-hot: ATTACK_AIR (id 54) |
| 34 | p1_action_DAMAGE_71 | - | one-hot: DAMAGE_71 (id 71) |
| 35 | p1_action_DAMAGE_72 | - | one-hot: DAMAGE_72 (id 72) |
| 36 | p1_action_DAMAGE_73 | - | one-hot: DAMAGE_73 (id 73) |
| 37 | p1_action_LEDGE_CATCH_MOVE | - | one-hot: LEDGE_CATCH_MOVE (id 117) |
| 38 | p1_action_LEDGE_CATCH | - | one-hot: LEDGE_CATCH (id 118) |
| 39 | p1_action_LEDGE_HANG | - | one-hot: LEDGE_HANG (id 119) |
| 40 | p1_action_DEAD_ENTRY | - | one-hot: DEAD_ENTRY (id 181) |
| 41 | p1_action_REBIRTH_PLATFORM | - | one-hot: REBIRTH_PLATFORM (id 182) |
| 42 | p1_action_KO | - | one-hot: KO (id 470) |
| 43 | p1_action_SPECIAL_HI | - | one-hot: SPECIAL_HI (id 478) |
| 44 | p1_action_S505 | - | one-hot: S505 (id 505) |
| 45 | p1_action_OTHER | - | one-hot: OTHER (every other status id) |
| 46 | p1_dx | 100 | fighter field `dx` |
| 47 | p1_dy | 100 | fighter field `dy` |
| 48 | p1_distance | 200 | distance between the fighters (hypot(dx, dy)) |
| 49 | p1_facing_rel | 1 | fighter field `facing_rel` |
| 50 | p1_is_ledge | - | 1.0 if action_state is one of 117, 118, 119, 120, 121, 122, 123, 124 |
| 51 | p1_is_special | - | 1.0 if action_state is one of 476, 477, 478, 479 |
| 52 | p1_is_helpless | - | 1.0 if action_state is one of 16 |
| 53 | p1_is_ko_rebirth | - | 1.0 if action_state is one of 470, 181, 182 |
| 54 | p1_is_damage | - | 1.0 if action_state is one of 71, 72, 73, 74, 75 |
| 55 | p1_is_guard | - | 1.0 if action_state is one of 27, 28, 29 |
| 56 | p2_x | 100 | fighter field `x` |
| 57 | p2_y | 100 | fighter field `y` |
| 58 | p2_vx | 50 | fighter field `vx` (units/second) |
| 59 | p2_vy | 50 | fighter field `vy` (units/second) |
| 60 | p2_damage | 100 | fighter field `damage` |
| 61 | p2_facing | 1 | fighter field `facing` |
| 62 | p2_on_ground | 1 | fighter field `on_ground` |
| 63 | p2_is_actionable | 1 | fighter field `is_actionable` |
| 64 | p2_jumps_left | 2 | fighter field `jumps_left` |
| 65 | p2_action_frame | 60 | fighter field `action_frame` |
| 66 | p2_shield | 1 | fighter field `shield` |
| 67 | p2_dist_to_blast | 300 | fighter field `dist_to_blast` |
| 68 | p2_hitstun | 1 | fighter field `hitstun` |
| 69 | p2_is_on_rebirth | 1 | fighter field `is_on_rebirth` |
| 70 | p2_action_WAIT | - | one-hot: WAIT (id 0) |
| 71 | p2_action_DASH | - | one-hot: DASH (id 3) |
| 72 | p2_action_S7 | - | one-hot: S7 (id 7) |
| 73 | p2_action_JUMP_SQUAT | - | one-hot: JUMP_SQUAT (id 10) |
| 74 | p2_action_JUMP | - | one-hot: JUMP (id 11) |
| 75 | p2_action_JUMP_AERIAL | - | one-hot: JUMP_AERIAL (id 12) |
| 76 | p2_action_FALL | - | one-hot: FALL (id 14) |
| 77 | p2_action_HELPLESS_FALL | - | one-hot: HELPLESS_FALL (id 16) |
| 78 | p2_action_LANDING | - | one-hot: LANDING (id 22) |
| 79 | p2_action_LANDING_AIR | - | one-hot: LANDING_AIR (id 24) |
| 80 | p2_action_GUARD_ON | - | one-hot: GUARD_ON (id 27) |
| 81 | p2_action_GUARD | - | one-hot: GUARD (id 28) |
| 82 | p2_action_S32 | - | one-hot: S32 (id 32) |
| 83 | p2_action_S33 | - | one-hot: S33 (id 33) |
| 84 | p2_action_ESCAPE_AIR | - | one-hot: ESCAPE_AIR (id 34) |
| 85 | p2_action_ATTACK_JAB | - | one-hot: ATTACK_JAB (id 39) |
| 86 | p2_action_S41 | - | one-hot: S41 (id 41) |
| 87 | p2_action_S43 | - | one-hot: S43 (id 43) |
| 88 | p2_action_S44 | - | one-hot: S44 (id 44) |
| 89 | p2_action_ATTACK_AIR | - | one-hot: ATTACK_AIR (id 54) |
| 90 | p2_action_DAMAGE_71 | - | one-hot: DAMAGE_71 (id 71) |
| 91 | p2_action_DAMAGE_72 | - | one-hot: DAMAGE_72 (id 72) |
| 92 | p2_action_DAMAGE_73 | - | one-hot: DAMAGE_73 (id 73) |
| 93 | p2_action_LEDGE_CATCH_MOVE | - | one-hot: LEDGE_CATCH_MOVE (id 117) |
| 94 | p2_action_LEDGE_CATCH | - | one-hot: LEDGE_CATCH (id 118) |
| 95 | p2_action_LEDGE_HANG | - | one-hot: LEDGE_HANG (id 119) |
| 96 | p2_action_DEAD_ENTRY | - | one-hot: DEAD_ENTRY (id 181) |
| 97 | p2_action_REBIRTH_PLATFORM | - | one-hot: REBIRTH_PLATFORM (id 182) |
| 98 | p2_action_KO | - | one-hot: KO (id 470) |
| 99 | p2_action_SPECIAL_HI | - | one-hot: SPECIAL_HI (id 478) |
| 100 | p2_action_S505 | - | one-hot: S505 (id 505) |
| 101 | p2_action_OTHER | - | one-hot: OTHER (every other status id) |
| 102 | p2_dx | 100 | fighter field `dx` |
| 103 | p2_dy | 100 | fighter field `dy` |
| 104 | p2_distance | 200 | distance between the fighters (hypot(dx, dy)) |
| 105 | p2_facing_rel | 1 | fighter field `facing_rel` |
| 106 | p2_is_ledge | - | 1.0 if action_state is one of 117, 118, 119, 120, 121, 122, 123, 124 |
| 107 | p2_is_special | - | 1.0 if action_state is one of 476, 477, 478, 479 |
| 108 | p2_is_helpless | - | 1.0 if action_state is one of 16 |
| 109 | p2_is_ko_rebirth | - | 1.0 if action_state is one of 470, 181, 182 |
| 110 | p2_is_damage | - | 1.0 if action_state is one of 71, 72, 73, 74, 75 |
| 111 | p2_is_guard | - | 1.0 if action_state is one of 27, 28, 29 |

## Curated action-state one-hot (32 values)

One-hot block of 32 values per fighter: the ids below in this
order, then `OTHER` (index 31) for every other status id.

| index | name | status id |
| --- | --- | --- |
| 0 | WAIT | 0 |
| 1 | DASH | 3 |
| 2 | S7 | 7 |
| 3 | JUMP_SQUAT | 10 |
| 4 | JUMP | 11 |
| 5 | JUMP_AERIAL | 12 |
| 6 | FALL | 14 |
| 7 | HELPLESS_FALL | 16 |
| 8 | LANDING | 22 |
| 9 | LANDING_AIR | 24 |
| 10 | GUARD_ON | 27 |
| 11 | GUARD | 28 |
| 12 | S32 | 32 |
| 13 | S33 | 33 |
| 14 | ESCAPE_AIR | 34 |
| 15 | ATTACK_JAB | 39 |
| 16 | S41 | 41 |
| 17 | S43 | 43 |
| 18 | S44 | 44 |
| 19 | ATTACK_AIR | 54 |
| 20 | DAMAGE_71 | 71 |
| 21 | DAMAGE_72 | 72 |
| 22 | DAMAGE_73 | 73 |
| 23 | LEDGE_CATCH_MOVE | 117 |
| 24 | LEDGE_CATCH | 118 |
| 25 | LEDGE_HANG | 119 |
| 26 | DEAD_ENTRY | 181 |
| 27 | REBIRTH_PLATFORM | 182 |
| 28 | KO | 470 |
| 29 | SPECIAL_HI | 478 |
| 30 | S505 | 505 |
| 31 | OTHER | - |

## Action-state family flags

One 0/1 value per fighter, after the relative block. The ids are from `memory.status_kinds`.

| flag | 1.0 when action_state is one of |
| --- | --- |
| is_ledge | 117, 118, 119, 120, 121, 122, 123, 124 |
| is_special | 476, 477, 478, 479 |
| is_helpless | 16 |
| is_ko_rebirth | 470, 181, 182 |
| is_damage | 71, 72, 73, 74, 75 |
| is_guard | 27, 28, 29 |

## Common action states (id < 480)

Ids below `kinds.FIGHTER_STATUS_BASE` (480) are the same for every fighter.

| id | name | group |
| --- | --- | --- |
| 0 | wait | idle |
| 1 | walk | move |
| 2 | walk_brake | move |
| 3 | dash | move |
| 4 | run | move |
| 5 | run_brake | move |
| 6 | turn | move |
| 7 | turn_dash | move |
| 8 | turn_run | move |
| 9 | turn_run_brake | move |
| 10 | jump_squat | jump |
| 11 | jump | jump |
| 12 | jump_aerial | jump |
| 13 | fly | fall |
| 14 | fall | fall |
| 15 | fall_aerial | fall |
| 16 | fall_special | helpless |
| 17 | squat | move |
| 18 | squat_wait | move |
| 19 | squat_f | move |
| 20 | squat_b | move |
| 21 | squat_rv | move |
| 22 | landing | landing |
| 23 | landing_light | landing |
| 24 | landing_attack_air | attack_air |
| 25 | landing_fall_special | helpless |
| 26 | landing_damage_light | landing |
| 27 | guard_on | shield |
| 28 | guard | shield |
| 29 | guard_off | shield |
| 30 | guard_damage | shield |
| 31 | escape | dodge |
| 32 | escape_f | dodge |
| 33 | escape_b | dodge |
| 34 | escape_air | air_dodge |
| 35 | escape_air_slide | air_dodge |
| 36 | rebound_stop | other |
| 37 | rebound | other |
| 38 | rebound_jump | other |
| 39 | attack | attack |
| 40 | attack_100 | attack |
| 41 | attack_dash | attack |
| 42 | attack_s3 | attack |
| 43 | attack_hi3 | attack |
| 44 | attack_lw3 | attack |
| 45 | attack_s4_start | smash |
| 46 | attack_s4_hold | smash |
| 47 | attack_s4 | smash |
| 48 | attack_lw4_start | smash |
| 49 | attack_lw4_hold | smash |
| 50 | attack_lw4 | smash |
| 51 | attack_hi4_start | smash |
| 52 | attack_hi4_hold | smash |
| 53 | attack_hi4 | smash |
| 54 | attack_air | attack_air |
| 55 | catch | grab |
| 56 | catch_pull | grab |
| 57 | catch_dash | grab |
| 58 | catch_dash_pull | grab |
| 59 | catch_turn | grab |
| 60 | catch_wait | grab |
| 61 | catch_attack | grab |
| 62 | catch_cut | grab |
| 63 | catch_jump | grab |
| 64 | throw | throw |
| 65 | capture_pulled | grabbed |
| 66 | capture_wait | grabbed |
| 67 | capture_damage | grabbed |
| 68 | capture_cut | grabbed |
| 69 | capture_jump | grabbed |
| 70 | thrown | throw |
| 71 | damage | hitstun |
| 72 | damage_air | hitstun |
| 73 | damage_fly | hitstun |
| 74 | damage_fly_roll | tumble |
| 75 | damage_fly_meteor | hitstun |
| 76 | damage_fly_reflect_lr | hitstun |
| 77 | damage_fly_reflect_u | hitstun |
| 78 | damage_fly_reflect_d | hitstun |
| 79 | damage_fall | tumble |
| 80 | down | down |
| 81 | down_spot | down |
| 82 | down_continue | down |
| 83 | down_wait | down |
| 84 | down_wait_continue | down |
| 85 | down_eat | down |
| 86 | lay_down | down |
| 87 | down_stand | down |
| 88 | down_stand_fb | down |
| 89 | down_stand_attack | attack |
| 90 | down_damage | hitstun |
| 91 | down_reflect_lr | down |
| 92 | shield_break_fly | shield_break |
| 93 | shield_break_fall | shield_break |
| 94 | shield_break_down | shield_break |
| 95 | furafura_stand | shield_break |
| 96 | furafura | shield_break |
| 97 | furafura_end | shield_break |
| 98 | damage_song_start | hitstun |
| 99 | damage_song | hitstun |
| 100 | damage_song_fall | hitstun |
| 101 | damage_song_end | hitstun |
| 102 | bind | grabbed |
| 103 | passive | tech |
| 104 | passive_fb | tech |
| 105 | passive_wall | tech |
| 106 | passive_wall_jump | tech |
| 107 | passive_ceil | tech |
| 108 | stop_wall | other |
| 109 | stop_ceil | other |
| 110 | wall_jump | jump |
| 111 | attach_wall | other |
| 112 | attach_wall_wait | other |
| 113 | detach_wall | other |
| 114 | detach_wall_fall | other |
| 115 | detach_wall_jump | other |
| 116 | pass | fall |
| 117 | cliff_catch_move | ledge |
| 118 | cliff_catch | ledge |
| 119 | cliff_wait | ledge |
| 120 | cliff_attack | attack |
| 121 | cliff_climb | ledge |
| 122 | cliff_escape | ledge |
| 123 | cliff_jump1 | ledge |
| 124 | cliff_jump2 | ledge |
| 125 | cliff_jump3 | ledge |
| 126 | ottotto | move |
| 127 | ottotto_wait | move |
| 128 | miss_foot | other |
| 129 | glide_start | other |
| 130 | glide | other |
| 131 | glide_landing | other |
| 132 | glide_attack | other |
| 133 | glide_end | other |
| 134 | slip | down |
| 135 | slip_damage | down |
| 136 | slip_wait | down |
| 137 | slip_stand | down |
| 138 | slip_stand_attack | attack |
| 139 | slip_stand_f | down |
| 140 | slip_stand_b | down |
| 141 | item_light_pickup | other |
| 142 | item_heavy_pickup | other |
| 143 | item_throw | other |
| 144 | item_throw_dash | other |
| 145 | item_lift_wait | other |
| 146 | item_lift_turn | other |
| 147 | item_lift_walk | other |
| 148 | item_throw_heavy | other |
| 149 | item_swing | other |
| 150 | item_swing_s3 | other |
| 151 | item_swing_s4_start | other |
| 152 | item_swing_s4 | other |
| 153 | item_swing_s4_hold | other |
| 154 | item_swing_dash | other |
| 155 | item_shoot_wait | other |
| 156 | item_shoot_walk_f | other |
| 157 | item_shoot_walk_brake_f | other |
| 158 | item_shoot_walk_b | other |
| 159 | item_shoot_walk_brake_b | other |
| 160 | item_shoot_turn | other |
| 161 | item_shoot_jump_squat | other |
| 162 | item_shoot_jump | other |
| 163 | item_shoot_jump_aerial | other |
| 164 | item_shoot_fly | other |
| 165 | item_shoot_air | other |
| 166 | item_shoot_landing | other |
| 167 | item_screw_jump | other |
| 168 | item_screw_jump_aerial | other |
| 169 | item_screw_fall | other |
| 170 | item_assist_hoist | other |
| 171 | swim_dive | other |
| 172 | swim_rise | other |
| 173 | swim_up | other |
| 174 | swim_wait | other |
| 175 | swim | other |
| 176 | swim_end | other |
| 177 | swim_turn | other |
| 178 | swim_jump | other |
| 179 | swim_drown | other |
| 180 | swim_drown_out | other |
| 181 | dead | ko |
| 182 | rebirth | ko |
| 183 | plate_wait | other |
| 184 | tread_jump | other |
| 185 | tread_damage | other |
| 186 | tread_damage_rv | other |
| 187 | tread_damage_air | other |
| 188 | tread_fall | other |
| 189 | clung_ganon | grabbed |
| 190 | catched_ganon | grab |
| 191 | catched_air_ganon | grab |
| 192 | catched_air_fall_ganon | grab |
| 193 | catched_air_end_ganon | grab |
| 194 | catched_cut_ganon | grab |
| 195 | clung_captain | grabbed |
| 196 | koopa_dived | grabbed |
| 197 | shouldered_donkey_start | grabbed |
| 198 | shouldered_donkey | grabbed |
| 199 | shouldered_donkey_thrown | grabbed |
| 200 | bury | other |
| 201 | bury_wait | other |
| 202 | bury_jump | other |
| 203 | ice | other |
| 204 | ice_jump | other |
| 205 | gimmick_door | other |
| 206 | gimmick_barrel | other |
| 207 | gimmick_spring | other |
| 208 | gimmick_spring_jump | other |
| 209 | gimmick_spring_back | other |
| 210 | gimmick_pipe | other |
| 211 | gimmick_tornado | other |
| 212 | gimmick_fish_capture | other |
| 213 | gimmick_drum | other |
| 214 | warpstar | other |
| 215 | warpstar_jump | other |
| 216 | dragoon_ride | other |
| 217 | hammer_wait | other |
| 218 | hammer_walk | other |
| 219 | hammer_turn | other |
| 220 | hammer_jump_squat | other |
| 221 | hammer_jump | other |
| 222 | hammer_fall | other |
| 223 | hammer_landing | other |
| 224 | link_final | final |
| 225 | link_final_arrow_hit | final |
| 226 | pit_fall | other |
| 227 | throw_kirby | throw |
| 228 | big | other |
| 229 | small | other |
| 230 | swallowed | grabbed |
| 231 | swallowed_cancel | grabbed |
| 232 | swallowed_canceled | grabbed |
| 233 | swallowed_capture | grabbed |
| 234 | swallowed_drink | grabbed |
| 235 | swallowed_thrown | grabbed |
| 236 | swallowed_thrown_star | grabbed |
| 237 | bitten_wario_start | grabbed |
| 238 | bitten_wario | grabbed |
| 239 | bitten_wario_end | grabbed |
| 240 | clung_diddy | grabbed |
| 241 | clung_damage_diddy | grabbed |
| 242 | clung_thrown_diddy | grabbed |
| 243 | capture_yoshi | grabbed |
| 244 | yoshi_egg | other |
| 245 | capture_pulled_yoshi | grabbed |
| 246 | capture_wait_yoshi | grabbed |
| 247 | capture_damage_yoshi | grabbed |
| 248 | air_lasso | other |
| 249 | air_lasso_reach | other |
| 250 | air_lasso_hang | other |
| 251 | air_lasso_rewind | other |
| 252 | air_lasso_failure | other |
| 253 | air_lasso_landing | other |
| 254 | catched_reflet | grab |
| 255 | capture_masterhand | grabbed |
| 256 | killer | other |
| 257 | item_grass_pull | other |
| 258 | gimmick_eaten | other |
| 259 | genesis_shoot_start | other |
| 260 | genesis_shoot | other |
| 261 | genesis_shoot_end | other |
| 262 | genesis_get | other |
| 263 | demo | other |
| 264 | capture_item | grabbed |
| 265 | capture_beetle | grabbed |
| 266 | capture_blackhole | grabbed |
| 267 | capture_beitcrane | grabbed |
| 268 | capture_kawasaki | grabbed |
| 269 | capture_driver | grabbed |
| 270 | capture_mimikkyu | grabbed |
| 271 | capture_claptrap | grabbed |
| 272 | kasey_warp | other |
| 273 | ladder_catch | other |
| 274 | ladder_catch_bottom | other |
| 275 | ladder | other |
| 276 | ladder_attack | other |
| 277 | ladder_end | other |
| 278 | cliff_robbed | ledge |
| 279 | metaknight_final_damage_fly | final |
| 280 | metaknight_final_damage | final |
| 281 | metaknight_final_damage_fall | final |
| 282 | item_rocketbelt_hover | other |
| 283 | item_rocketbelt_hover_keep | other |
| 284 | item_rocketbelt_hop | other |
| 285 | item_specialflag_hoist | other |
| 286 | killer_jump | other |
| 287 | final_visual_attack_other | final |
| 288 | captain_final_start | final |
| 289 | captain_final_furafura | final |
| 290 | captain_final_clash | final |
| 291 | captain_final_end | final |
| 292 | capture_bossgalaga | grabbed |
| 293 | rockman_final_target_scene01 | final |
| 294 | rockman_final_target_scene02 | final |
| 295 | rockman_final_target_end | final |
| 296 | duckhunt_final_start | final |
| 297 | duckhunt_final_furafura | final |
| 298 | duckhunt_final_end | final |
| 299 | pacman_final_eaten | final |
| 300 | shulk_final_start | final |
| 301 | shulk_final_furafura | final |
| 302 | shulk_final_end | final |
| 303 | murabito_final_capture | final |
| 304 | palutena_final_blackhole | final |
| 305 | kirby_final_capture | final |
| 306 | littlemac_ko_capture | other |
| 307 | capture_nabbit | grabbed |
| 308 | capture_mastercore | grabbed |
| 309 | luigi_final_vacuum | final |
| 310 | luigi_final_shoot | final |
| 311 | ike_final_damage_fly | final |
| 312 | ike_final_damage | final |
| 313 | ike_final_damage_fall | final |
| 314 | zoroark_final_damage_fly | final |
| 315 | zoroark_final_damage | final |
| 316 | zoroark_final_damage_fall | final |
| 317 | miifighter_final_damage_fly | final |
| 318 | miifighter_final_damage | final |
| 319 | miifighter_final_damage_fall | final |
| 320 | gekkouga_final_damage_fly | final |
| 321 | gekkouga_final_damage | final |
| 322 | gekkouga_final_damage_fall | final |
| 323 | reflet_final_damage_fly | final |
| 324 | reflet_final_damage | final |
| 325 | reflet_final_damage_fall | final |
| 326 | mewtwo_thrown | other |
| 327 | psychobreak | other |
| 328 | saving_damage | hitstun |
| 329 | saving_damage_fly | hitstun |
| 330 | ryu_final_damage | final |
| 331 | ryu_final_damage_fly | final |
| 332 | saving_damage_air | hitstun |
| 333 | cloud_final_damage_fly | final |
| 334 | cloud_final_damage | final |
| 335 | cloud_final_damage_fall | final |
| 336 | gimmick_odin_slashed | other |
| 337 | bayonetta_final_target_start | final |
| 338 | bayonetta_final_target_damage | final |
| 339 | bayonetta_final_target_start2 | final |
| 340 | bayonetta_final_target_damage2 | final |
| 341 | bayonetta_final_target_end | final |
| 342 | kamui_pierce | other |
| 343 | kamui_final_target_start | final |
| 344 | kamui_final_target_damage | final |
| 345 | kamui_final_target_end | final |
| 346 | dedede_final_target_start | final |
| 347 | dedede_final_target_damage | final |
| 348 | dedede_final_target_end | final |
| 349 | fox_final_target_start | final |
| 350 | fox_final_target_damage | final |
| 351 | fox_final_target_end | final |
| 352 | falco_final_target_start | final |
| 353 | falco_final_target_damage | final |
| 354 | falco_final_target_end | final |
| 355 | krool_final_target_start | final |
| 356 | krool_final_target_damage | final |
| 357 | krool_final_target_end | final |
| 358 | gaogaen_final_target_start | final |
| 359 | gaogaen_final_target_damage | final |
| 360 | gaogaen_final_target_end | final |
| 361 | wario_final_target_start | final |
| 362 | wario_final_target_damage | final |
| 363 | wario_final_target_end | final |
| 364 | ridley_final_target_start | final |
| 365 | ridley_final_target_damage | final |
| 366 | ridley_final_target_end | final |
| 367 | item_starring | other |
| 368 | item_starring_shoot | other |
| 369 | catched_ridley | grab |
| 370 | dragged_ridley | other |
| 371 | stabbed_ridley | other |
| 372 | stabbed_damage | other |
| 373 | free_move | other |
| 374 | swing_gaogaen_catched | other |
| 375 | swing_gaogaen_thrown | other |
| 376 | swing_gaogaen_attach_rope | other |
| 377 | swing_gaogaen_return | other |
| 378 | swing_gaogaen_lariat | other |
| 379 | swing_gaogaen_shoulder | other |
| 380 | swing_gaogaen_failure | other |
| 381 | final_jump_end | final |
| 382 | sheik_final_capture | final |
| 383 | littlemac_final_damage_fly | final |
| 384 | littlemac_final_damage | final |
| 385 | pikachu_final_damage_fly | final |
| 386 | koopa_final_damage_fly | final |
| 387 | miifighter_counter_thrown | other |
| 388 | miifighter_suplex_catched | other |
| 389 | miifighter_suplex_thrown | other |
| 390 | miifighter_suplex_air_captured | other |
| 391 | miifighter_suplex_air_fall | other |
| 392 | miifighter_suplex_air_landing | other |
| 393 | miiswordsman_counter_damage | other |
| 394 | capture_pulled_fishingrod | grabbed |
| 395 | capture_pulled_octopus | grabbed |
| 396 | capture_wait_octopus | grabbed |
| 397 | roulette | other |
| 398 | roulette_furafura | other |
| 399 | simon_final_target_start | final |
| 400 | simon_final_target_damage | final |
| 401 | simon_final_target_end | final |
| 402 | chrom_final_target_damage | final |
| 403 | yoshi_final_target_start | final |
| 404 | yoshi_final_target_damage | final |
| 405 | yoshi_final_target_end | final |
| 406 | metamon_out | other |
| 407 | boss_entry | other |
| 408 | boss_dead | other |
| 409 | suicide_bomb | other |
| 410 | clung_thrown_blank_diddy | grabbed |
| 411 | packun_final_capture | final |
| 412 | capture_jack_wire | grabbed |
| 413 | jack_final_target_start | final |
| 414 | jack_final_target_damage | final |
| 415 | jack_final_target_end | final |
| 416 | brave_final_target_start | final |
| 417 | brave_final_target_damage | final |
| 418 | brave_final_target_end | final |
| 419 | damage_sleep_start | hitstun |
| 420 | damage_sleep | hitstun |
| 421 | damage_sleep_fall | hitstun |
| 422 | damage_sleep_end | hitstun |
| 423 | sleep_start | other |
| 424 | sleep | other |
| 425 | sleep_fall | other |
| 426 | sleep_end | other |
| 427 | buddy_final_target_start | final |
| 428 | buddy_final_target_damage | final |
| 429 | buddy_final_target_end | final |
| 430 | dolly_super_special2_capture | other |
| 431 | dolly_final_target_wait | final |
| 432 | dolly_final_target_start | final |
| 433 | dolly_final_target_damage | final |
| 434 | dolly_final_target_end | final |
| 435 | dolly_stage_dead | other |
| 436 | capture_master_sword | grabbed |
| 437 | master_final_target_start | final |
| 438 | master_final_target_damage | final |
| 439 | master_final_target_end | final |
| 440 | tantan_final_target_start | final |
| 441 | tantan_final_target_damage | final |
| 442 | tantan_final_target_end | final |
| 443 | gimmick_jump_board | other |
| 444 | gimmick_jump_board_jump | other |
| 445 | damage_fly_reflect_jump_board | hitstun |
| 446 | catched_pickel_trolley | grab |
| 447 | capture_pulled_pickel | grabbed |
| 448 | pickel_final_target_wait | final |
| 449 | pickel_final_target_start | final |
| 450 | pickel_final_target_damage | final |
| 451 | pickel_final_target_end | final |
| 452 | element_final_target_start | final |
| 453 | element_final_target_damage | final |
| 454 | element_final_target_end | final |
| 455 | fist_down | other |
| 456 | fist_down2 | other |
| 457 | fist_down3 | other |
| 458 | demon_dived | grabbed |
| 459 | demon_final_target_start | final |
| 460 | demon_final_target_damage | final |
| 461 | demon_final_target_end | final |
| 462 | edge_final_target_start | final |
| 463 | edge_final_target_damage | final |
| 464 | edge_final_target_end | final |
| 465 | trail_rebound | other |
| 466 | capture_trail_keyhole | grabbed |
| 467 | trail_final_target_start | final |
| 468 | trail_final_target_damage | final |
| 469 | trail_final_target_end | final |
| 470 | standby | ko |
| 471 | appeal | taunt |
| 472 | smash_appeal | taunt |
| 473 | entry | other |
| 474 | win | other |
| 475 | lose | other |
| 476 | special_n | special_n |
| 477 | special_s | special_s |
| 478 | special_hi | special_hi |
| 479 | special_lw | special_lw |

## Character-specific action states (id >= 480)

Only the fighters in `ssbu_gym.rules.CHARACTERS` are listed. Ids from 480 up are the
fighter's own; `status_group` groups them by name.

### mario

| id | name | group |
| --- | --- | --- |
| 481 | special_lw_charge | special_lw |
| 482 | special_lw_shoot | special_lw |

### donkey

| id | name | group |
| --- | --- | --- |
| 481 | super_lift_wait | throw |
| 482 | super_lift_walk | throw |
| 483 | super_lift_turn | throw |
| 484 | super_lift_jump_squat | throw |
| 485 | super_lift_jump_squat_b | throw |
| 486 | super_lift_jump | throw |
| 487 | super_lift_fall | throw |
| 488 | super_lift_landing | throw |
| 489 | super_lift_pass | throw |
| 490 | shoulder_start | throw |
| 491 | shoulder_wait | throw |
| 492 | shoulder_walk | throw |
| 493 | shoulder_turn | throw |
| 494 | shoulder_jump_squat | throw |
| 495 | shoulder_jump_squat_b | throw |
| 496 | shoulder_jump | throw |
| 497 | shoulder_fall | throw |
| 498 | shoulder_landing | throw |
| 499 | shoulder_pass | throw |
| 500 | shoulder_end | throw |
| 501 | throw_f_f | throw |
| 502 | throw_f_b | throw |
| 503 | throw_f_hi | throw |
| 504 | throw_f_lw | throw |
| 505 | special_n_loop | special_n |
| 506 | special_n_cancel | special_n |
| 507 | special_n_jump_cancel | special_n |
| 508 | special_n_attack | special_n |
| 509 | special_n_end | special_n |
| 510 | special_lw_loop | special_lw |
| 511 | special_lw_end | special_lw |
| 512 | final_attack | final |
| 513 | final_end | final |

### link

| id | name | group |
| --- | --- | --- |
| 481 | shield_guard | shield |
| 482 | special_hi_hold | special_hi |
| 483 | special_hi_end | special_hi |
| 484 | special_s2 | special_s |
| 485 | special_lw_blast | special_lw |
| 486 | final_dash | final |
| 487 | final_combo | final |

### samus

| id | name | group |
| --- | --- | --- |
| 481 | special_n_h | special_n |
| 482 | special_n_c | special_n |
| 483 | special_n_f | special_n |
| 484 | special_n_e | special_n |
| 485 | special_n_jump_cancel | special_n |
| 486 | special_ground_lw | special_lw |
| 487 | special_air_lw | special_lw |
| 488 | bomb_jump | special |
| 489 | bomb_jump_g | special |
| 490 | bomb_jump_a | special |
| 491 | special_s1g | special_s |
| 492 | special_s1a | special_s |
| 493 | special_s2g | special_s |
| 494 | special_s2a | special_s |
| 495 | final_szerosuit | final |
| 496 | final_start_g | final |
| 497 | final_start_a | final |
| 498 | final_loop_g | final |
| 499 | final_loop_a | final |
| 500 | final_end_g | final |
| 501 | final_end_a | final |

### samusd

No table of its own; the game reuses `samus`'s table (`kinds.STATUS_BASE`).

| id | name | group |
| --- | --- | --- |
| 481 | special_n_h | special_n |
| 482 | special_n_c | special_n |
| 483 | special_n_f | special_n |
| 484 | special_n_e | special_n |
| 485 | special_n_jump_cancel | special_n |
| 486 | special_ground_lw | special_lw |
| 487 | special_air_lw | special_lw |
| 488 | bomb_jump | special |
| 489 | bomb_jump_g | special |
| 490 | bomb_jump_a | special |
| 491 | special_s1g | special_s |
| 492 | special_s1a | special_s |
| 493 | special_s2g | special_s |
| 494 | special_s2a | special_s |
| 495 | final_szerosuit | final |
| 496 | final_start_g | final |
| 497 | final_start_a | final |
| 498 | final_loop_g | final |
| 499 | final_loop_a | final |
| 500 | final_end_g | final |
| 501 | final_end_a | final |

### yoshi

| id | name | group |
| --- | --- | --- |
| 481 | special_n_1 | special_n |
| 482 | special_n_2 | special_n |
| 483 | special_s_loop | special_s |
| 484 | special_s_end | special_s |
| 485 | special_s_turn | special_s |
| 486 | special_air_s_jump | special_s |
| 487 | special_lw_to_air | special_lw |
| 488 | special_air_lw | special_lw |
| 489 | special_lw_landing | special_lw |
| 490 | final_dash | final |
| 491 | final_dash_end | final |
| 492 | final_hit | final |
| 493 | final_scene01 | final |
| 494 | final_end | final |

### kirby

| id | name | group |
| --- | --- | --- |
| 481 | special_n_loop | special_n |
| 482 | special_n_end | special_n |
| 483 | special_n_swallow_wait | special_n |
| 484 | special_n_swallow | special_n |
| 485 | special_n_eat_wait | special_n |
| 486 | special_n_eat_wait_jump | special_n |
| 487 | special_n_eat_wait_fall | special_n |
| 488 | special_n_eat_walk | special_n |
| 489 | special_n_eat_jump1 | special_n |
| 490 | special_n_eat_jump2 | special_n |
| 491 | special_n_eat_fall | special_n |
| 492 | special_n_eat_pass | special_n |
| 493 | special_n_eat_landing | special_n |
| 494 | special_n_eat_turn | special_n |
| 495 | special_n_eat_turn_air | special_n |
| 496 | special_n_drink_item | special_n |
| 497 | special_n_drink | special_n |
| 498 | special_n_spit | special_n |
| 499 | special_s_wait | special_s |
| 500 | special_s_walk | special_s |
| 501 | special_s_turn | special_s |
| 502 | special_s_jump_squat | special_s |
| 503 | special_s_jump | special_s |
| 504 | special_s_pass | special_s |
| 505 | special_s_fall | special_s |
| 506 | special_s_landing | special_s |
| 507 | special_s_attack | special_s |
| 508 | special_hi2 | special_hi |
| 509 | special_hi3 | special_hi |
| 510 | special_hi4 | special_hi |
| 511 | stone_stone | special |
| 512 | stone_end | special |
| 513 | final_calling | final |
| 514 | final_up_nabe | final |
| 515 | final_attack | final |
| 516 | final_down_nabe | final |
| 517 | final_end | final |
| 518 | miifighter_special_n | special_n |
| 519 | miifighter_special_n2_loop | special_n |
| 520 | miifighter_special_n2_attack | special_n |
| 521 | miifighter_special_n2_cancel | special_n |
| 522 | miifighter_special_n3_turn | special_n |
| 523 | miiswordsman_special_n | special_n |
| 524 | miiswordsman_special_n1_loop | special_n |
| 525 | miiswordsman_special_n1_end | special_n |
| 526 | miiswordsman_special_n1_end_max | special_n |
| 527 | miigunner_special_n | special_n |
| 528 | miigunner_special_n1_start | special_n |
| 529 | miigunner_special_n1_hold | special_n |
| 530 | miigunner_special_n1_cancel | special_n |
| 531 | miigunner_special_n1_fire | special_n |
| 532 | miigunner_special_air_n1_start | special_n |
| 533 | miigunner_special_air_n1_fire | special_n |
| 534 | captain_special_n | special_n |
| 535 | captain_special_n_turn | special_n |
| 536 | pikachu_special_n | special_n |
| 537 | pichu_special_n | special_n |
| 538 | metaknight_special_n | special_n |
| 539 | metaknight_special_n_spin | special_n |
| 540 | metaknight_special_n_end | special_n |
| 541 | sonic_special_n | special_n |
| 542 | sonic_special_n_homing | special_n |
| 543 | sonic_special_n_homing_start | special_n |
| 544 | sonic_special_n_fail | special_n |
| 545 | sonic_special_n_rebound | special_n |
| 546 | sonic_special_n_landing | special_n |
| 547 | sonic_special_n_cancel | special_n |
| 548 | sonic_special_n_hit | special_n |
| 549 | mario_special_n | special_n |
| 550 | fox_special_n | special_n |
| 551 | falco_special_n | special_n |
| 552 | pzenigame_special_n | special_n |
| 553 | pzenigame_special_n_charge | special_n |
| 554 | pzenigame_special_n_shoot | special_n |
| 555 | plizardon_special_n | special_n |
| 556 | pfushigisou_special_n | special_n |
| 557 | pfushigisou_special_n_loop | special_n |
| 558 | pfushigisou_special_n_end | special_n |
| 559 | wario_special_n | special_n |
| 560 | wario_special_n_open_wait | special_n |
| 561 | wario_special_n_end | special_n |
| 562 | wario_special_n_bite_start | special_n |
| 563 | wario_special_n_bite | special_n |
| 564 | wario_special_n_bite_end | special_n |
| 565 | wario_special_n_item | special_n |
| 566 | wario_special_n_food | special_n |
| 567 | wario_special_n_bomb | special_n |
| 568 | wario_special_n_large | special_n |
| 569 | wario_special_n_eat | special_n |
| 570 | peach_special_n | special_n |
| 571 | peach_special_n_hit | special_n |
| 572 | daisy_special_n | special_n |
| 573 | daisy_special_n_hit | special_n |
| 574 | yoshi_special_n | special_n |
| 575 | yoshi_special_n_1 | special_n |
| 576 | yoshi_special_n_2 | special_n |
| 577 | zelda_special_n | special_n |
| 578 | sheik_special_n | special_n |
| 579 | sheik_special_n_loop | special_n |
| 580 | sheik_special_n_shoot | special_n |
| 581 | sheik_special_n_cancel | special_n |
| 582 | ness_special_n | special_n |
| 583 | ness_special_n_hold | special_n |
| 584 | ness_special_n_fire | special_n |
| 585 | ness_special_n_end | special_n |
| 586 | donkey_special_n | special_n |
| 587 | donkey_special_n_loop | special_n |
| 588 | donkey_special_n_cancel | special_n |
| 589 | donkey_special_n_jump_cancel | special_n |
| 590 | donkey_special_n_attack | special_n |
| 591 | donkey_special_n_end | special_n |
| 592 | luigi_special_n | special_n |
| 593 | ike_special_n | special_n |
| 594 | ike_special_n_loop | special_n |
| 595 | ike_special_n_end | special_n |
| 596 | ike_special_n_end_mdl | special_n |
| 597 | ike_special_n_end_max | special_n |
| 598 | marth_special_n | special_n |
| 599 | marth_special_n_loop | special_n |
| 600 | marth_special_n_end | special_n |
| 601 | marth_special_n_end_max | special_n |
| 602 | purin_special_n | special_n |
| 603 | purin_special_n_hold | special_n |
| 604 | purin_special_n_hold_max | special_n |
| 605 | purin_special_n_roll | special_n |
| 606 | purin_special_n_roll_air | special_n |
| 607 | purin_special_n_turn | special_n |
| 608 | purin_special_n_end | special_n |
| 609 | purin_special_n_hit_end | special_n |
| 610 | diddy_special_n | special_n |
| 611 | diddy_special_n_charge | special_n |
| 612 | diddy_special_n_shoot | special_n |
| 613 | diddy_special_n_danger | special_n |
| 614 | diddy_special_n_blow | special_n |
| 615 | robot_special_n | special_n |
| 616 | dedede_special_n | special_n |
| 617 | dedede_special_n_loop | special_n |
| 618 | dedede_special_n_end | special_n |
| 619 | dedede_special_n_swallow_wait | special_n |
| 620 | dedede_special_n_swallow | special_n |
| 621 | dedede_special_n_eat_wait | special_n |
| 622 | dedede_special_n_eat_wait_jump | special_n |
| 623 | dedede_special_n_eat_wait_fall | special_n |
| 624 | dedede_special_n_eat_walk | special_n |
| 625 | dedede_special_n_eat_jump1 | special_n |
| 626 | dedede_special_n_eat_jump2 | special_n |
| 627 | dedede_special_n_eat_fall | special_n |
| 628 | dedede_special_n_eat_wait_pass | special_n |
| 629 | dedede_special_n_eat_pass | special_n |
| 630 | dedede_special_n_eat_landing | special_n |
| 631 | dedede_special_n_eat_turn | special_n |
| 632 | dedede_special_n_eat_turn_air | special_n |
| 633 | dedede_special_n_drink_item | special_n |
| 634 | dedede_special_n_spit | special_n |
| 635 | dedede_special_n_shot_object_hit | special_n |
| 636 | pikmin_special_n | special_n |
| 637 | ganon_special_n | special_n |
| 638 | ganon_special_n_turn | special_n |
| 639 | link_special_n | special_n |
| 640 | toonlink_special_n | special_n |
| 641 | younglink_special_n | special_n |
| 642 | lucario_special_n | special_n |
| 643 | lucario_special_n_hold | special_n |
| 644 | lucario_special_n_max | special_n |
| 645 | lucario_special_n_shoot | special_n |
| 646 | lucario_special_n_cancel | special_n |
| 647 | samus_special_n | special_n |
| 648 | samus_special_n_h | special_n |
| 649 | samus_special_n_c | special_n |
| 650 | samus_special_n_jump_cancel | special_n |
| 651 | samus_special_n_f | special_n |
| 652 | samus_special_n_e | special_n |
| 653 | samusd_special_n | special_n |
| 654 | samusd_special_n_h | special_n |
| 655 | samusd_special_n_c | special_n |
| 656 | samusd_special_n_jump_cancel | special_n |
| 657 | samusd_special_n_f | special_n |
| 658 | samusd_special_n_e | special_n |
| 659 | koopa_special_n | special_n |
| 660 | pit_special_n | special_n |
| 661 | pit_special_n_charge | special_n |
| 662 | pit_special_n_dir | special_n |
| 663 | pit_special_n_turn | special_n |
| 664 | pit_special_n_shoot | special_n |
| 665 | gamewatch_special_n | special_n |
| 666 | szerosuit_special_n | special_n |
| 667 | szerosuit_special_n_shoot | special_n |
| 668 | szerosuit_special_n_shoot_h | special_n |
| 669 | szerosuit_special_n_landing | special_n |
| 670 | mariod_special_n | special_n |
| 671 | lucina_special_n | special_n |
| 672 | lucina_special_n_loop | special_n |
| 673 | lucina_special_n_end | special_n |
| 674 | lucina_special_n_end_max | special_n |
| 675 | pitb_special_n | special_n |
| 676 | pitb_special_n_charge | special_n |
| 677 | pitb_special_n_dir | special_n |
| 678 | pitb_special_n_turn | special_n |
| 679 | pitb_special_n_shoot | special_n |
| 680 | rosetta_special_n | special_n |
| 681 | rosetta_special_n_charge | special_n |
| 682 | rosetta_special_n_shoot | special_n |
| 683 | rosetta_special_n_return | special_n |
| 684 | wiifit_special_n | special_n |
| 685 | wiifit_special_n_hold | special_n |
| 686 | wiifit_special_n_shoot | special_n |
| 687 | wiifit_special_n_cancel | special_n |
| 688 | wiifit_special_n_jump_cancel | special_n |
| 689 | wiifit_special_n_end | special_n |
| 690 | littlemac_special_n | special_n |
| 691 | littlemac_special_n_start | special_n |
| 692 | littlemac_special_n_max_dash | special_n |
| 693 | littlemac_special_n_max_dash_turn | special_n |
| 694 | littlemac_special_n_max_dash_end | special_n |
| 695 | littlemac_special_n_dash | special_n |
| 696 | littlemac_special_n_dash_turn | special_n |
| 697 | littlemac_special_n2 | special_n |
| 698 | murabito_special_n | special_n |
| 699 | murabito_special_n_search | special_n |
| 700 | murabito_special_n_pocket | special_n |
| 701 | murabito_special_n_failure | special_n |
| 702 | murabito_special_n_take_out | special_n |
| 703 | palutena_special_n | special_n |
| 704 | palutena_special_n1_attack | special_n |
| 705 | palutena_special_n1_end | special_n |
| 706 | reflet_special_n | special_n |
| 707 | reflet_special_n_hold | special_n |
| 708 | reflet_special_n_cancel | special_n |
| 709 | reflet_special_n_jump_cancel | special_n |
| 710 | reflet_special_n_shoot | special_n |
| 711 | reflet_special_n_tron_start | special_n |
| 712 | reflet_special_n_tron_hold | special_n |
| 713 | reflet_special_n_tron_end | special_n |
| 714 | duckhunt_special_n | special_n |
| 715 | koopajr_special_n | special_n |
| 716 | koopajr_special_n_hold | special_n |
| 717 | koopajr_special_n_shoot | special_n |
| 718 | shulk_special_n | special_n |
| 719 | shulk_special_n_action | special_n |
| 720 | gekkouga_special_n | special_n |
| 721 | gekkouga_special_n_hold | special_n |
| 722 | gekkouga_special_n_shot | special_n |
| 723 | gekkouga_special_n_max_start | special_n |
| 724 | gekkouga_special_n_max_shot | special_n |
| 725 | pacman_special_n | special_n |
| 726 | pacman_special_n_hold | special_n |
| 727 | pacman_special_n_shoot | special_n |
| 728 | pacman_special_n_cancel | special_n |
| 729 | pacman_special_n_jump_cancel | special_n |
| 730 | rockman_special_n | special_n |
| 731 | mewtwo_special_n | special_n |
| 732 | mewtwo_special_n_hold | special_n |
| 733 | mewtwo_special_n_max | special_n |
| 734 | mewtwo_special_n_shoot | special_n |
| 735 | mewtwo_special_n_cancel | special_n |
| 736 | ryu_special_n | special_n |
| 737 | ryu_special_n_command | special_n |
| 738 | ryu_special_n2_command | special_n |
| 739 | ken_special_n | special_n |
| 740 | ken_special_n_command | special_n |
| 741 | ken_special_n2_command | special_n |
| 742 | lucas_special_n | special_n |
| 743 | lucas_special_n_hold | special_n |
| 744 | lucas_special_n_fire | special_n |
| 745 | lucas_special_n_end | special_n |
| 746 | roy_special_n | special_n |
| 747 | roy_special_n_loop | special_n |
| 748 | roy_special_n_turn | special_n |
| 749 | roy_special_n_end | special_n |
| 750 | roy_special_n_end2 | special_n |
| 751 | roy_special_n_end3 | special_n |
| 752 | roy_special_n_end_max | special_n |
| 753 | chrom_special_n | special_n |
| 754 | chrom_special_n_loop | special_n |
| 755 | chrom_special_n_turn | special_n |
| 756 | chrom_special_n_end | special_n |
| 757 | chrom_special_n_end2 | special_n |
| 758 | chrom_special_n_end3 | special_n |
| 759 | chrom_special_n_end_max | special_n |
| 760 | cloud_special_n | special_n |
| 761 | bayonetta_special_n | special_n |
| 762 | bayonetta_special_n_charge | special_n |
| 763 | bayonetta_special_n_fire | special_n |
| 764 | bayonetta_special_n_end | special_n |
| 765 | kamui_special_n | special_n |
| 766 | kamui_special_n_hold | special_n |
| 767 | kamui_special_n_shoot | special_n |
| 768 | kamui_special_n_bite | special_n |
| 769 | snake_special_n | special_n |
| 770 | snake_special_n_hold_wait | special_n |
| 771 | snake_special_n_hold_walk_f | special_n |
| 772 | snake_special_n_hold_walk_brake_f | special_n |
| 773 | snake_special_n_hold_walk_b | special_n |
| 774 | snake_special_n_hold_walk_brake_b | special_n |
| 775 | snake_special_n_hold_dash_f | special_n |
| 776 | snake_special_n_hold_dash_b | special_n |
| 777 | snake_special_n_hold_jump_squat | special_n |
| 778 | snake_special_n_hold_jump | special_n |
| 779 | snake_special_n_hold_jump_aerial | special_n |
| 780 | snake_special_n_hold_air | special_n |
| 781 | snake_special_n_hold_landing | special_n |
| 782 | snake_special_n_throw | special_n |
| 783 | snake_special_n_ear_close | special_n |
| 784 | ridley_special_n | special_n |
| 785 | ridley_special_n_charge | special_n |
| 786 | ridley_special_n_shoot | special_n |
| 787 | ridley_special_n_failure | special_n |
| 788 | inkling_special_n | special_n |
| 789 | inkling_special_n_shoot | special_n |
| 790 | inkling_special_n_end | special_n |
| 791 | krool_special_n | special_n |
| 792 | krool_special_n_suction | special_n |
| 793 | krool_special_n_loop | special_n |
| 794 | krool_special_n_end | special_n |
| 795 | krool_special_n_swallow | special_n |
| 796 | krool_special_n_spit | special_n |
| 797 | gaogaen_special_n | special_n |
| 798 | popo_special_n | special_n |
| 799 | nana_special_n | special_n |
| 800 | wolf_special_n | special_n |
| 801 | simon_special_n | special_n |
| 802 | richter_special_n | special_n |
| 803 | shizue_special_n | special_n |
| 804 | shizue_special_n_search | special_n |
| 805 | shizue_special_n_pocket | special_n |
| 806 | shizue_special_n_failure | special_n |
| 807 | shizue_special_n_take_out | special_n |
| 808 | packun_special_n | special_n |
| 809 | packun_special_n_loop | special_n |
| 810 | packun_special_n_wait | special_n |
| 811 | packun_special_n_shoot | special_n |
| 812 | packun_special_n_end | special_n |
| 813 | packun_special_n_hit_end | special_n |
| 814 | packun_special_n_failure | special_n |
| 815 | jack_special_n | special_n |
| 816 | jack_special_n_escape | special_n |
| 817 | jack_special_n_jump | special_n |
| 818 | jack_special_n_barrage_start | special_n |
| 819 | jack_special_n_barrage | special_n |
| 820 | jack_special_n_barrage_end | special_n |
| 821 | jack_special_n_landing | special_n |
| 822 | brave_special_n | special_n |
| 823 | brave_special_n_shoot | special_n |
| 824 | brave_special_n_cancel | special_n |
| 825 | brave_special_n_hold | special_n |
| 826 | brave_special_n_jump_cancel | special_n |
| 827 | buddy_special_n | special_n |
| 828 | buddy_special_n_shoot_start | special_n |
| 829 | buddy_special_n_shoot | special_n |
| 830 | buddy_special_n_shoot_walk_f | special_n |
| 831 | buddy_special_n_shoot_walk_b | special_n |
| 832 | buddy_special_n_shoot_turn | special_n |
| 833 | buddy_special_n_shoot_jump_squat | special_n |
| 834 | buddy_special_n_shoot_jump | special_n |
| 835 | buddy_special_n_shoot_jump_aerial | special_n |
| 836 | buddy_special_n_shoot_air | special_n |
| 837 | buddy_special_n_shoot_fall | special_n |
| 838 | buddy_special_n_shoot_air_turn | special_n |
| 839 | buddy_special_n_shoot_landing | special_n |
| 840 | buddy_special_n_shoot_end | special_n |
| 841 | dolly_special_n | special_n |
| 842 | master_special_n | special_n |
| 843 | master_special_n_turn | special_n |
| 844 | master_special_n_hold | special_n |
| 845 | master_special_n_shoot | special_n |
| 846 | master_special_n_max_shoot | special_n |
| 847 | master_special_n_cancel | special_n |
| 848 | master_special_n_jump_cancel | special_n |
| 849 | tantan_special_n | special_n |
| 850 | tantan_special_n_shoot | special_n |
| 851 | tantan_special_n_end | special_n |
| 852 | pickel_special_n | special_n |
| 853 | pickel_special_n1_wait | special_n |
| 854 | pickel_special_n1_walk | special_n |
| 855 | pickel_special_n1_walk_back | special_n |
| 856 | pickel_special_n1_jump_squat | special_n |
| 857 | pickel_special_n1_jump | special_n |
| 858 | pickel_special_n1_jump_aerial | special_n |
| 859 | pickel_special_n1_fall | special_n |
| 860 | pickel_special_n1_fall_aerial | special_n |
| 861 | pickel_special_n1_landing | special_n |
| 862 | pickel_special_n1_landing_light | special_n |
| 863 | pickel_special_n3_wait | special_n |
| 864 | pickel_special_n3_walk | special_n |
| 865 | pickel_special_n3_walk_back | special_n |
| 866 | pickel_special_n3_jump_squat | special_n |
| 867 | pickel_special_n3_jump | special_n |
| 868 | pickel_special_n3_jump_aerial | special_n |
| 869 | pickel_special_n3_fall | special_n |
| 870 | pickel_special_n3_fall_aerial | special_n |
| 871 | pickel_special_n3_landing | special_n |
| 872 | pickel_special_n3_landing_light | special_n |
| 873 | eflame_special_n | special_n |
| 874 | eflame_special_n_hold | special_n |
| 875 | eflame_special_n_attack | special_n |
| 876 | eflame_special_n_end | special_n |
| 877 | elight_special_n | special_n |
| 878 | elight_special_n_hold | special_n |
| 879 | elight_special_n_end | special_n |
| 880 | demon_special_n_ground_start | special_n |
| 881 | demon_special_n_ground_shoot | special_n |
| 882 | demon_special_n_air_start | special_n |
| 883 | demon_special_n_air_shoot | special_n |
| 884 | edge_special_n | special_n |
| 885 | edge_special_n_shoot | special_n |
| 886 | edge_special_n_cancel | special_n |
| 887 | edge_special_n_jump_cancel | special_n |
| 888 | trail_special_n1 | special_n |
| 889 | trail_special_n1_shoot | special_n |
| 890 | trail_special_n1_end | special_n |
| 891 | trail_special_n2 | special_n |
| 892 | trail_special_n3 | special_n |

### fox

| id | name | group |
| --- | --- | --- |
| 481 | special_hi_rush | special_hi |
| 482 | special_hi_rush_end | special_hi |
| 483 | special_hi_bound | special_hi |
| 484 | special_lw_loop | special_lw |
| 485 | special_lw_hit | special_lw |
| 486 | special_lw_end | special_lw |
| 487 | final_ready | final |
| 488 | final_scene01 | final |
| 489 | final_end | final |

### pikachu

| id | name | group |
| --- | --- | --- |
| 481 | special_hi_warp | special_hi |
| 482 | special_hi_end | special_hi |
| 483 | special_s_hold | special_s |
| 484 | special_s_weak | special_s |
| 485 | special_s_attack | special_s |
| 486 | special_s_end | special_s |
| 487 | special_lw_hit | special_lw |
| 488 | final_dash | final |
| 489 | final_dash_end | final |
| 490 | final_hit | final |
| 491 | final_attack | final |
| 492 | final_attack_2 | final |
| 493 | final_attack_finish | final |
| 494 | final_return | final |
| 495 | final_end | final |

### luigi

| id | name | group |
| --- | --- | --- |
| 481 | special_s_charge | special_s |
| 482 | special_s_ram | special_s |
| 483 | special_s_breath | special_s |
| 484 | special_s_end | special_s |
| 485 | special_s_wall | special_s |
| 486 | special_hi_drop | special_hi |
| 487 | special_hi_fall | special_hi |
| 488 | special_hi_landing_fall | special_hi |
| 489 | final_vacuum | final |
| 490 | final_shoot_ready | final |
| 491 | final_shoot | final |
| 492 | final_end | final |
| 493 | final_fail | final |

### ness

| id | name | group |
| --- | --- | --- |
| 481 | special_n_hold | special_n |
| 482 | special_n_fire | special_n |
| 483 | special_n_end | special_n |
| 484 | special_hi_hold | special_hi |
| 485 | special_hi_end | special_hi |
| 486 | special_hi_attack | special_hi |
| 487 | special_hi_reflect | special_hi |
| 488 | special_hi_again | special_hi |
| 489 | special_lw_hold | special_lw |
| 490 | special_lw_hit | special_lw |
| 491 | special_lw_end | special_lw |
| 492 | final_attack | final |

### captain

| id | name | group |
| --- | --- | --- |
| 481 | special_n_turn | special_n |
| 482 | special_s_end | special_s |
| 483 | special_hi_cling | special_hi |
| 484 | special_hi_throw | special_hi |
| 485 | special_lw_end | special_lw |
| 486 | special_lw_wall_end | special_lw |
| 487 | final_ride | final |
| 488 | final_scene01 | final |
| 489 | final_scene02 | final |
| 490 | final_scene03 | final |
| 491 | final_end | final |

### purin

| id | name | group |
| --- | --- | --- |
| 481 | special_n_hold | special_n |
| 482 | special_n_hold_max | special_n |
| 483 | special_n_roll | special_n |
| 484 | special_n_roll_air | special_n |
| 485 | special_n_turn | special_n |
| 486 | special_n_end | special_n |
| 487 | special_n_hit_end | special_n |
| 488 | final_wait | final |
| 489 | final_end | final |

### peach

| id | name | group |
| --- | --- | --- |
| 481 | special_s_jump | special_s |
| 482 | special_s_hit_end | special_s |
| 483 | special_s_away_end | special_s |
| 484 | special_hi_fall | special_hi |
| 485 | special_hi_air_end | special_hi |
| 486 | special_hi_landing | special_hi |
| 487 | special_n_hit | special_n |
| 488 | uniq_float_start | special |
| 489 | uniq_float | special |

### daisy

No table of its own; the game reuses `peach`'s table (`kinds.STATUS_BASE`).

| id | name | group |
| --- | --- | --- |
| 481 | special_s_jump | special_s |
| 482 | special_s_hit_end | special_s |
| 483 | special_s_away_end | special_s |
| 484 | special_hi_fall | special_hi |
| 485 | special_hi_air_end | special_hi |
| 486 | special_hi_landing | special_hi |
| 487 | special_n_hit | special_n |
| 488 | uniq_float_start | special |
| 489 | uniq_float | special |

### koopa

| id | name | group |
| --- | --- | --- |
| 481 | special_hi_g | special_hi |
| 482 | special_hi_a | special_hi |
| 483 | special_lw_g | special_lw |
| 484 | special_lw_a | special_lw |
| 485 | special_lw_l | special_lw |
| 486 | special_s_squat | special_s |
| 487 | special_s_jump | special_s |
| 488 | special_s_fall | special_s |
| 489 | special_s_landing | special_s |
| 490 | final_end | final |

### sheik

| id | name | group |
| --- | --- | --- |
| 481 | special_n_loop | special_n |
| 482 | special_n_shoot | special_n |
| 483 | special_n_cancel | special_n |
| 484 | special_s_hold | special_s |
| 485 | special_s_fire | special_s |
| 486 | special_s_end | special_s |
| 487 | special_hi_move | special_hi |
| 488 | special_hi_end | special_hi |
| 489 | special_lw_attack | special_lw |
| 490 | special_lw_return | special_lw |
| 491 | special_lw_landing | special_lw |
| 492 | final_start | final |
| 493 | final_dash | final |
| 494 | final_dash_end | final |
| 495 | final_hit | final |
| 496 | final_attack | final |
| 497 | final_finish | final |
| 498 | final_end | final |

### zelda

| id | name | group |
| --- | --- | --- |
| 481 | special_s_loop | special_s |
| 482 | special_s_end | special_s |
| 483 | special_hi_2 | special_hi |
| 484 | special_hi_3 | special_hi |
| 485 | special_lw_charge | special_lw |
| 486 | special_lw_end | special_lw |
| 487 | final_start | final |
| 488 | final_loop | final |
| 489 | final_finish | final |
| 490 | final_end | final |

### mariod

No table of its own; the game reuses `mario`'s table (`kinds.STATUS_BASE`).

| id | name | group |
| --- | --- | --- |
| 481 | special_lw_charge | special_lw |
| 482 | special_lw_shoot | special_lw |

### pichu

No table of its own; the game reuses `pikachu`'s table (`kinds.STATUS_BASE`).

| id | name | group |
| --- | --- | --- |
| 481 | special_hi_warp | special_hi |
| 482 | special_hi_end | special_hi |
| 483 | special_s_hold | special_s |
| 484 | special_s_weak | special_s |
| 485 | special_s_attack | special_s |
| 486 | special_s_end | special_s |
| 487 | special_lw_hit | special_lw |
| 488 | final_dash | final |
| 489 | final_dash_end | final |
| 490 | final_hit | final |
| 491 | final_attack | final |
| 492 | final_attack_2 | final |
| 493 | final_attack_finish | final |
| 494 | final_return | final |
| 495 | final_end | final |

### falco

| id | name | group |
| --- | --- | --- |
| 481 | special_s_fall_landing | special_s |
| 482 | special_hi_rush | special_hi |
| 483 | special_hi_rush_end | special_hi |
| 484 | special_hi_bound | special_hi |
| 485 | final_ready | final |
| 486 | final_scene01 | final |
| 487 | final_end | final |

### marth

| id | name | group |
| --- | --- | --- |
| 481 | special_n_loop | special_n |
| 482 | special_n_end | special_n |
| 483 | special_n_end_max | special_n |
| 484 | special_s2 | special_s |
| 485 | special_s3 | special_s |
| 486 | special_s4 | special_s |
| 487 | special_lw_hit | special_lw |
| 488 | final_dash | final |
| 489 | final_dash_end | final |
| 490 | final_end | final |

### lucina

No table of its own; the game reuses `marth`'s table (`kinds.STATUS_BASE`).

| id | name | group |
| --- | --- | --- |
| 481 | special_n_loop | special_n |
| 482 | special_n_end | special_n |
| 483 | special_n_end_max | special_n |
| 484 | special_s2 | special_s |
| 485 | special_s3 | special_s |
| 486 | special_s4 | special_s |
| 487 | special_lw_hit | special_lw |
| 488 | final_dash | final |
| 489 | final_dash_end | final |
| 490 | final_end | final |

### younglink

No table of its own; the game reuses `link`'s table (`kinds.STATUS_BASE`).

| id | name | group |
| --- | --- | --- |
| 481 | shield_guard | shield |
| 482 | special_hi_hold | special_hi |
| 483 | special_hi_end | special_hi |
| 484 | special_s2 | special_s |
| 485 | special_lw_blast | special_lw |
| 486 | final_dash | final |
| 487 | final_combo | final |

### ganon

| id | name | group |
| --- | --- | --- |
| 481 | special_n_turn | special_n |
| 482 | special_s_catch | special_s |
| 483 | special_air_s_catch | special_s |
| 484 | special_air_s_fall | special_s |
| 485 | special_air_s_end | special_s |
| 486 | special_hi_cling | special_hi |
| 487 | special_hi_throw | special_hi |
| 488 | special_lw_end | special_lw |
| 489 | special_lw_wall_end | special_lw |
| 490 | final_attack | final |
| 491 | final_end | final |

### mewtwo

| id | name | group |
| --- | --- | --- |
| 481 | special_n_hold | special_n |
| 482 | special_n_max | special_n |
| 483 | special_n_shoot | special_n |
| 484 | special_n_cancel | special_n |
| 485 | special_s_throw | special_s |
| 486 | special_hi_2 | special_hi |
| 487 | special_hi_3 | special_hi |
| 488 | final_end | final |

### roy

| id | name | group |
| --- | --- | --- |
| 481 | special_n_loop | special_n |
| 482 | special_n_turn | special_n |
| 483 | special_n_end | special_n |
| 484 | special_n_end2 | special_n |
| 485 | special_n_end3 | special_n |
| 486 | special_n_end_max | special_n |
| 487 | special_s2 | special_s |
| 488 | special_s3 | special_s |
| 489 | special_s4 | special_s |
| 490 | special_hi_2 | special_hi |
| 491 | special_hi_3 | special_hi |
| 492 | special_hi_4 | special_hi |
| 493 | special_lw_hit | special_lw |
| 494 | final_end | final |
| 495 | final_dash | final |
| 496 | final_dash_end | final |
| 497 | final_attack | final |

### chrom

No table of its own; the game reuses `roy`'s table (`kinds.STATUS_BASE`).

| id | name | group |
| --- | --- | --- |
| 481 | special_n_loop | special_n |
| 482 | special_n_turn | special_n |
| 483 | special_n_end | special_n |
| 484 | special_n_end2 | special_n |
| 485 | special_n_end3 | special_n |
| 486 | special_n_end_max | special_n |
| 487 | special_s2 | special_s |
| 488 | special_s3 | special_s |
| 489 | special_s4 | special_s |
| 490 | special_hi_2 | special_hi |
| 491 | special_hi_3 | special_hi |
| 492 | special_hi_4 | special_hi |
| 493 | special_lw_hit | special_lw |
| 494 | final_end | final |
| 495 | final_dash | final |
| 496 | final_dash_end | final |
| 497 | final_attack | final |

### gamewatch

| id | name | group |
| --- | --- | --- |
| 481 | special_hi_fall | special_hi |
| 482 | special_hi_close | special_hi |
| 483 | special_lw_wait_start | special_lw |
| 484 | special_lw_wait | special_lw |
| 485 | special_lw_catch | special_lw |
| 486 | special_lw_reflect | special_lw |
| 487 | special_lw_shoot | special_lw |
| 488 | special_lw_end | special_lw |
| 489 | final_wait | final |
| 490 | final_walk | final |
| 491 | final_dash | final |
| 492 | final_run | final |
| 493 | final_run_brake | final |
| 494 | final_turn | final |
| 495 | final_turn_dash | final |
| 496 | final_turn_run | final |
| 497 | final_jump_squat | final |
| 498 | final_jump | final |
| 499 | final_jump_aerial | final |
| 500 | final_fall | final |
| 501 | final_fall_aerial | final |
| 502 | final_pass | final |
| 503 | final_landing | final |
| 504 | final_landing_light | final |
| 505 | final_swim_dive | final |
| 506 | final_swim_rise | final |
| 507 | final_swim_wait | final |
| 508 | final_swim_walk | final |
| 509 | final_swim_dash | final |
| 510 | final_swim_run | final |
| 511 | final_swim_run_brake | final |
| 512 | final_swim_turn | final |
| 513 | final_swim_turn_dash | final |
| 514 | final_swim_turn_run | final |
| 515 | final_swim_jump_squat | final |
| 516 | final_end | final |

### metaknight

| id | name | group |
| --- | --- | --- |
| 481 | special_n_spin | special_n |
| 482 | special_n_end | special_n |
| 483 | special_s_rush | special_s |
| 484 | special_s_end | special_s |
| 485 | special_lw_attack | special_lw |
| 486 | special_lw_end | special_lw |
| 487 | special_air_hi_start | special_hi |
| 488 | special_hi_loop | special_hi |
| 489 | final_hit_wait | final |
| 490 | final_squat | final |
| 491 | final_jump | final |
| 492 | final_attack | final |
| 493 | final_end | final |
| 494 | attack_lw3 | attack |
| 495 | attack_s3 | attack |

### pit

| id | name | group |
| --- | --- | --- |
| 481 | special_n_charge | special_n |
| 482 | special_n_dir | special_n |
| 483 | special_n_turn | special_n |
| 484 | special_n_shoot | special_n |
| 485 | special_s_end | special_s |
| 486 | special_s_landing | special_s |
| 487 | special_hi_rush | special_hi |
| 488 | special_hi_rush_end | special_hi |
| 489 | special_lw_hold | special_lw |
| 490 | special_lw_end | special_lw |
| 491 | final_wait | final |
| 492 | final_attack | final |
| 493 | final_end | final |

### pitb

No table of its own; the game reuses `pit`'s table (`kinds.STATUS_BASE`).

| id | name | group |
| --- | --- | --- |
| 481 | special_n_charge | special_n |
| 482 | special_n_dir | special_n |
| 483 | special_n_turn | special_n |
| 484 | special_n_shoot | special_n |
| 485 | special_s_end | special_s |
| 486 | special_s_landing | special_s |
| 487 | special_hi_rush | special_hi |
| 488 | special_hi_rush_end | special_hi |
| 489 | special_lw_hold | special_lw |
| 490 | special_lw_end | special_lw |
| 491 | final_wait | final |
| 492 | final_attack | final |
| 493 | final_end | final |

### szerosuit

| id | name | group |
| --- | --- | --- |
| 481 | special_n_shoot | special_n |
| 482 | special_n_shoot_h | special_n |
| 483 | special_n_landing | special_n |
| 484 | special_lw_start | special_lw |
| 485 | special_lw_kick | special_lw |
| 486 | special_lw_step | special_lw |
| 487 | special_lw_flip | special_lw |
| 488 | special_lw_landing | special_lw |
| 489 | special_lw_kick_landing | special_lw |
| 490 | final_lock_on | final |
| 491 | final_end | final |

### wario

| id | name | group |
| --- | --- | --- |
| 481 | special_n_open_wait | special_n |
| 482 | special_n_end | special_n |
| 483 | special_n_bite_start | special_n |
| 484 | special_n_bite | special_n |
| 485 | special_n_bite_end | special_n |
| 486 | special_n_item | special_n |
| 487 | special_n_food | special_n |
| 488 | special_n_bomb | special_n |
| 489 | special_n_large | special_n |
| 490 | special_n_eat | special_n |
| 491 | special_s_start | special_s |
| 492 | special_s_search | special_s |
| 493 | special_s_ride | special_s |
| 494 | special_s_drive | special_s |
| 495 | special_s_wheelie | special_s |
| 496 | special_s_bump | special_s |
| 497 | special_s_turn_start | special_s |
| 498 | special_s_turn_loop | special_s |
| 499 | special_s_turn_end | special_s |
| 500 | special_s_escape_start | special_s |
| 501 | special_s_escape | special_s |
| 502 | special_s_down | special_s |
| 503 | special_s_thrown_out | special_s |
| 504 | special_s_appeal | special_s |
| 505 | special_hi_jump | special_hi |
| 506 | special_lw_landing | special_lw |
| 507 | final_dash | final |
| 508 | final_dash_end | final |
| 509 | final_ready | final |
| 510 | final_scene | final |
| 511 | final_end | final |

### snake

| id | name | group |
| --- | --- | --- |
| 481 | appeal_wait | special |
| 482 | appeal_end | special |
| 483 | special_n_hold_wait | special_n |
| 484 | special_n_hold_walk_f | special_n |
| 485 | special_n_hold_walk_brake_f | special_n |
| 486 | special_n_hold_walk_b | special_n |
| 487 | special_n_hold_walk_brake_b | special_n |
| 488 | special_n_hold_dash_f | special_n |
| 489 | special_n_hold_dash_b | special_n |
| 490 | special_n_hold_jump_squat | special_n |
| 491 | special_n_hold_jump | special_n |
| 492 | special_n_hold_jump_aerial | special_n |
| 493 | special_n_hold_air | special_n |
| 494 | special_n_hold_landing | special_n |
| 495 | special_n_throw | special_n |
| 496 | special_n_ear_close | special_n |
| 497 | special_s_operation | special_s |
| 498 | special_s_hit_end | special_s |
| 499 | special_s_away_end | special_s |
| 500 | special_hi_hang | special_hi |
| 501 | special_hi_cut | special_hi |
| 502 | special_lw_produce | special_lw |
| 503 | special_lw_establish_judge | special_lw |
| 504 | special_lw_establish_target | special_lw |
| 505 | special_lw_establish_ground | special_lw |
| 506 | special_lw_establish_wall | special_lw |
| 507 | special_lw_drop | special_lw |
| 508 | special_lw_exploding | special_lw |
| 509 | final_lock_on | final |
| 510 | final_camera_zoom | final |
| 511 | final_end | final |
| 512 | final_appeal | final |

### ike

| id | name | group |
| --- | --- | --- |
| 481 | special_n_loop | special_n |
| 482 | special_n_end | special_n |
| 483 | special_n_end_mdl | special_n |
| 484 | special_n_end_max | special_n |
| 485 | special_s_hold | special_s |
| 486 | special_s_dash | special_s |
| 487 | special_s_attack | special_s |
| 488 | special_s_end | special_s |
| 489 | special_hi_2 | special_hi |
| 490 | special_hi_3 | special_hi |
| 491 | special_hi_4 | special_hi |
| 492 | special_lw_hit | special_lw |
| 493 | final_hit | final |
| 494 | final_move | final |
| 495 | final_attack | final |
| 496 | final_fall | final |
| 497 | final_end | final |

### diddy

| id | name | group |
| --- | --- | --- |
| 481 | special_n_charge | special_n |
| 482 | special_n_shoot | special_n |
| 483 | special_n_danger | special_n |
| 484 | special_n_blow | special_n |
| 485 | special_s_jump | special_s |
| 486 | special_s_kick | special_s |
| 487 | special_s_kick_landing | special_s |
| 488 | special_s_stick | special_s |
| 489 | special_s_stick_attack | special_s |
| 490 | special_s_stick_attack2 | special_s |
| 491 | special_s_stick_jump | special_s |
| 492 | special_s_stick_jump2 | special_s |
| 493 | special_s_flip_landing | special_s |
| 494 | special_s_flip_fall | special_s |
| 495 | special_s_damage_fall | special_s |
| 496 | special_hi_charge | special_hi |
| 497 | special_hi_charge_damage | special_hi |
| 498 | special_hi_upper | special_hi |
| 499 | special_hi_upper_damage | special_hi |
| 500 | special_hi_hit_ceil | special_hi |
| 501 | special_hi_fall_roll | special_hi |
| 502 | special_lw_laugh | special_lw |
| 503 | final_start | final |
| 504 | final_wait_fly | final |
| 505 | final_fly | final |
| 506 | final_ready_charge | final |
| 507 | final_charge | final |
| 508 | final_finish_attack | final |
| 509 | final_ready_end | final |
| 510 | final_end | final |

### lucas

| id | name | group |
| --- | --- | --- |
| 481 | special_n_hold | special_n |
| 482 | special_n_fire | special_n |
| 483 | special_n_end | special_n |
| 484 | special_hi_hold | special_hi |
| 485 | special_hi_end | special_hi |
| 486 | special_hi_attack | special_hi |
| 487 | special_hi_reflect | special_hi |
| 488 | special_hi_again | special_hi |
| 489 | special_lw_hold | special_lw |
| 490 | special_lw_hit | special_lw |
| 491 | special_lw_end | special_lw |
| 492 | final_attack | final |

### sonic

| id | name | group |
| --- | --- | --- |
| 481 | special_n_homing_start | special_n |
| 482 | special_n_homing | special_n |
| 483 | special_n_fail | special_n |
| 484 | special_n_rebound | special_n |
| 485 | special_n_landing | special_n |
| 486 | special_n_cancel | special_n |
| 487 | special_n_hit | special_n |
| 488 | special_s_hold | special_s |
| 489 | special_s_hold_jump | special_s |
| 490 | special_s_dash | special_s |
| 491 | special_s_end | special_s |
| 492 | special_s_turn | special_s |
| 493 | special_s_rebound | special_s |
| 494 | spin_jump | special |
| 495 | special_hi_jump | special_hi |
| 496 | special_lw_hold | special_lw |
| 497 | special_lw_end | special_lw |
| 498 | final_end | final |

### dedede

| id | name | group |
| --- | --- | --- |
| 481 | special_n_loop | special_n |
| 482 | special_n_end | special_n |
| 483 | special_n_swallow_wait | special_n |
| 484 | special_n_swallow | special_n |
| 485 | special_n_eat_wait | special_n |
| 486 | special_n_eat_wait_jump | special_n |
| 487 | special_n_eat_wait_fall | special_n |
| 488 | special_n_eat_walk | special_n |
| 489 | special_n_eat_jump1 | special_n |
| 490 | special_n_eat_jump2 | special_n |
| 491 | special_n_eat_fall | special_n |
| 492 | special_n_eat_wait_pass | special_n |
| 493 | special_n_eat_pass | special_n |
| 494 | special_n_eat_landing | special_n |
| 495 | special_n_eat_turn | special_n |
| 496 | special_n_eat_turn_air | special_n |
| 497 | special_n_drink_item | special_n |
| 498 | special_n_spit | special_n |
| 499 | special_n_shot_object_hit | special_n |
| 500 | special_s_miss | special_s |
| 501 | special_s_get | special_s |
| 502 | special_hi_jump | special_hi |
| 503 | special_hi_landing | special_hi |
| 504 | special_hi_hit | special_hi |
| 505 | special_hi_failure | special_hi |
| 506 | special_hi_turn | special_hi |
| 507 | special_lw_wait | special_lw |
| 508 | special_lw_walk | special_lw |
| 509 | special_lw_turn | special_lw |
| 510 | special_lw_jump_squat | special_lw |
| 511 | special_lw_jump | special_lw |
| 512 | special_lw_pass | special_lw |
| 513 | special_lw_fall | special_lw |
| 514 | special_lw_landing | special_lw |
| 515 | special_lw_attack | special_lw |
| 516 | final_ready | final |
| 517 | final_scene01 | final |
| 518 | final_scene02 | final |
| 519 | final_scene03 | final |
| 520 | final_end | final |

### pikmin

| id | name | group |
| --- | --- | --- |
| 481 | final_fly | final |
| 482 | final_wait | final |
| 483 | final_fall | final |
| 484 | final_end | final |
| 485 | special_hi_wait | special_hi |
| 486 | special_hi_landing | special_hi |
| 487 | special_hi_end | special_hi |

### lucario

| id | name | group |
| --- | --- | --- |
| 481 | special_n_hold | special_n |
| 482 | special_n_max | special_n |
| 483 | special_n_shoot | special_n |
| 484 | special_n_cancel | special_n |
| 485 | special_s_throw | special_s |
| 486 | special_hi_rush | special_hi |
| 487 | special_hi_rush_end | special_hi |
| 488 | special_hi_bound | special_hi |
| 489 | special_lw_split | special_lw |
| 490 | special_lw_appear | special_lw |
| 491 | special_lw_end | special_lw |
| 492 | final_entry | final |
| 493 | final_hold | final |
| 494 | final_attack | final |
| 495 | final_end | final |

### robot

| id | name | group |
| --- | --- | --- |
| 481 | special_s_attack | special_s |
| 482 | special_s_end | special_s |
| 483 | special_hi_keep | special_hi |
| 484 | special_hi_attack | special_hi |
| 485 | special_hi_item_throw | special_hi |
| 486 | special_hi_item_shoot_air | special_hi |
| 487 | special_lw_hold | special_lw |
| 488 | special_lw_end | special_lw |
| 489 | final_loop | final |
| 490 | final_end | final |

### toonlink

No table of its own; the game reuses `link`'s table (`kinds.STATUS_BASE`).

| id | name | group |
| --- | --- | --- |
| 481 | shield_guard | shield |
| 482 | special_hi_hold | special_hi |
| 483 | special_hi_end | special_hi |
| 484 | special_s2 | special_s |
| 485 | special_lw_blast | special_lw |
| 486 | final_dash | final |
| 487 | final_combo | final |

### wolf

| id | name | group |
| --- | --- | --- |
| 481 | special_hi_rush | special_hi |
| 482 | special_hi_rush_end | special_hi |
| 483 | special_hi_bound | special_hi |
| 484 | special_lw_loop | special_lw |
| 485 | special_lw_hit | special_lw |
| 486 | special_lw_end | special_lw |
| 487 | final_jump | final |
| 488 | final_control | final |
| 489 | final_end | final |

### murabito

| id | name | group |
| --- | --- | --- |
| 481 | special_n_search | special_n |
| 482 | special_n_pocket | special_n |
| 483 | special_n_failure | special_n |
| 484 | special_n_take_out | special_n |
| 485 | special_s_ride | special_s |
| 486 | special_s_ride_loop | special_s |
| 487 | special_s_jump | special_s |
| 488 | special_s_fall | special_s |
| 489 | special_hi_wait | special_hi |
| 490 | special_hi_flap | special_hi |
| 491 | special_hi_turn | special_hi |
| 492 | special_hi_landing | special_hi |
| 493 | special_hi_end | special_hi |
| 494 | special_hi_detach | special_hi |
| 495 | special_hi_burst | special_hi |
| 496 | special_lw_plant | special_lw |
| 497 | special_lw_plant_fail | special_lw |
| 498 | special_lw_water_wait | special_lw |
| 499 | special_lw_water_walk_f | special_lw |
| 500 | special_lw_water_walk_brake_f | special_lw |
| 501 | special_lw_water_walk_b | special_lw |
| 502 | special_lw_water_walk_brake_b | special_lw |
| 503 | special_lw_water_dash_f | special_lw |
| 504 | special_lw_water_dash_b | special_lw |
| 505 | special_lw_water_jump_squat | special_lw |
| 506 | special_lw_water_jump | special_lw |
| 507 | special_lw_water_air | special_lw |
| 508 | special_lw_water_landing | special_lw |
| 509 | special_lw_deforest | special_lw |
| 510 | special_lw_deforest_hit | special_lw |
| 511 | final_surprise | final |
| 512 | final_money | final |
| 513 | final_cheer | final |
| 514 | final_happy | final |
| 515 | final_end | final |

### rockman

| id | name | group |
| --- | --- | --- |
| 481 | special_lw_shoot | special_lw |
| 482 | special_hi_jump | special_hi |
| 483 | rockbuster_shoot_wait | attack |
| 484 | rockbuster_shoot_walk | attack |
| 485 | rockbuster_shoot_walk_brake | attack |
| 486 | rockbuster_shoot_turn | attack |
| 487 | rockbuster_shoot_jump_squat | attack |
| 488 | rockbuster_shoot_jump | attack |
| 489 | rockbuster_shoot_air | attack |
| 490 | rockbuster_shoot_landing | attack |
| 491 | final_inhale | final |
| 492 | final_scene01 | final |
| 493 | final_scene02 | final |
| 494 | final_scene05 | final |
| 495 | final_end | final |

### wiifit

| id | name | group |
| --- | --- | --- |
| 481 | special_n_hold | special_n |
| 482 | special_n_shoot | special_n |
| 483 | special_n_cancel | special_n |
| 484 | special_n_jump_cancel | special_n |
| 485 | special_n_end | special_n |
| 486 | special_s_jump | special_s |
| 487 | special_s_heading | special_s |
| 488 | special_hi_jump | special_hi |
| 489 | special_hi_end | special_hi |
| 490 | special_lw_breath | special_lw |
| 491 | special_lw_success | special_lw |
| 492 | special_lw_failure | special_lw |
| 493 | final_hold | final |
| 494 | final_end | final |

### rosetta

| id | name | group |
| --- | --- | --- |
| 481 | special_n_charge | special_n |
| 482 | special_n_shoot | special_n |
| 483 | special_n_return | special_n |
| 484 | special_hi_jump | special_hi |
| 485 | special_hi_end | special_hi |

### littlemac

| id | name | group |
| --- | --- | --- |
| 481 | special_n_start | special_n |
| 482 | special_n_max_dash | special_n |
| 483 | special_n_max_dash_turn | special_n |
| 484 | special_n_max_dash_end | special_n |
| 485 | special_n_dash | special_n |
| 486 | special_n_dash_turn | special_n |
| 487 | special_n2 | special_n |
| 488 | special_s_jump | special_s |
| 489 | special_s_jump_end | special_s |
| 490 | special_s_blow | special_s |
| 491 | special_s_blow_end | special_s |
| 492 | special_hi_start | special_hi |
| 493 | special_hi_jump | special_hi |
| 494 | special_lw_hit | special_lw |
| 495 | final_dash | final |
| 496 | final_dash_end | final |
| 497 | final_hit | final |
| 498 | final_attack | final |
| 499 | final_end | final |

### gekkouga

| id | name | group |
| --- | --- | --- |
| 481 | special_n_hold | special_n |
| 482 | special_n_shot | special_n |
| 483 | special_n_max_start | special_n |
| 484 | special_n_max_shot | special_n |
| 485 | special_s_attack | special_s |
| 486 | special_s_end | special_s |
| 487 | special_hi_loop | special_hi |
| 488 | special_hi_wall_damage | special_hi |
| 489 | special_hi_end | special_hi |
| 490 | special_lw_hit | special_lw |
| 491 | special_lw_attack | special_lw |
| 492 | special_lw_end | special_lw |
| 493 | special_lw_landing | special_lw |
| 494 | special_lw_bound | special_lw |
| 495 | final_wait | final |
| 496 | final_end | final |

### palutena

| id | name | group |
| --- | --- | --- |
| 481 | special_hi_2 | special_hi |
| 482 | special_hi_3 | special_hi |
| 483 | special_lw_attack | special_lw |
| 484 | special_lw_reflect | special_lw |
| 485 | final_wait | final |
| 486 | final_beam_start | final |
| 487 | final_beam | final |
| 488 | final_beam_end | final |

### pacman

| id | name | group |
| --- | --- | --- |
| 481 | special_n_hold | special_n |
| 482 | special_n_shoot | special_n |
| 483 | special_n_cancel | special_n |
| 484 | special_n_jump_cancel | special_n |
| 485 | special_s_start | special_s |
| 486 | special_s_loop | special_s |
| 487 | special_s_change | special_s |
| 488 | special_s_move | special_s |
| 489 | special_s_return | special_s |
| 490 | special_s_dash | special_s |
| 491 | special_s_reflect_fall | special_s |
| 492 | special_hi_loop | special_hi |
| 493 | special_hi_end | special_hi |
| 494 | final_move | final |
| 495 | final_end | final |

### reflet

| id | name | group |
| --- | --- | --- |
| 481 | special_n_hold | special_n |
| 482 | special_n_cancel | special_n |
| 483 | special_n_jump_cancel | special_n |
| 484 | special_n_shoot | special_n |
| 485 | special_n_tron_start | special_n |
| 486 | special_n_tron_hold | special_n |
| 487 | special_n_tron_end | special_n |
| 488 | special_hi_2 | special_hi |
| 489 | special_hi_fail | special_hi |
| 490 | special_lw_capture | special_lw |
| 491 | special_lw_end | special_lw |
| 492 | final_start | final |
| 493 | final_fail | final |
| 494 | final_ready | final |
| 495 | final_end | final |
| 496 | final_chrom_entry | final |
| 497 | final_chrom_dash | final |
| 498 | final_chrom_launch | final |
| 499 | final_chrom_miss | final |
| 500 | final_chrom_rush | final |
| 501 | final_chrom_ready | final |
| 502 | final_chrom_attack | final |
| 503 | final_chrom_exit | final |
| 504 | resurrection_thundersword | special |
| 505 | resurrection_book | special |
| 506 | final_hit | final |
| 507 | final_move | final |
| 508 | final_attack | final |

### shulk

| id | name | group |
| --- | --- | --- |
| 481 | special_n_action | special_n |
| 482 | special_s_jump | special_s |
| 483 | special_s_fall | special_s |
| 484 | special_s_landing | special_s |
| 485 | special_hi_add | special_hi |
| 486 | special_lw_hit | special_lw |
| 487 | special_lw_n | special_lw |
| 488 | special_lw_attack | special_lw |
| 489 | final_ready | final |
| 490 | final_scene_entry | final |
| 491 | final_scene_attack | final |
| 492 | final_end | final |

### koopajr

| id | name | group |
| --- | --- | --- |
| 481 | special_n_hold | special_n |
| 482 | special_n_shoot | special_n |
| 483 | special_s_dash | special_s |
| 484 | special_s_jump | special_s |
| 485 | special_s_spin_turn | special_s |
| 486 | special_s_hit_wall | special_s |
| 487 | special_hi_shoot | special_hi |
| 488 | special_hi_fall | special_hi |
| 489 | special_hi_attack | special_hi |
| 490 | special_hi_escape | special_hi |
| 491 | special_hi_damage_end | special_hi |
| 492 | special_hi_landing | special_hi |
| 493 | final_draw | final |
| 494 | final_end | final |

### duckhunt

| id | name | group |
| --- | --- | --- |
| 481 | special_hi_fly | special_hi |
| 482 | special_hi_end | special_hi |
| 483 | closing_ear | special |
| 484 | final_ready | final |
| 485 | final_scene01 | final |
| 486 | final_scene02 | final |
| 487 | final_scene03 | final |
| 488 | final_scene04 | final |
| 489 | final_scene05 | final |
| 490 | final_end | final |

### ryu

| id | name | group |
| --- | --- | --- |
| 481 | attack_near | attack |
| 482 | attack_command1 | attack |
| 483 | attack_command2 | attack |
| 484 | turn_auto | move |
| 485 | squat_turn_auto | move |
| 486 | walk_back | move |
| 487 | walk_brake_back | move |
| 488 | miss_foot_back | special |
| 489 | dash_back | move |
| 490 | turn_run_back | move |
| 491 | special_n_command | special_n |
| 492 | special_n2_command | special_n |
| 493 | special_s_loop | special_s |
| 494 | special_s_end | special_s |
| 495 | special_s_command | special_s |
| 496 | special_hi_jump | special_hi |
| 497 | special_hi_fall | special_hi |
| 498 | special_hi_landing | special_hi |
| 499 | special_air_hi_end | special_hi |
| 500 | special_hi_command | special_hi |
| 501 | special_lw_attack | special_lw |
| 502 | special_lw_attack_turn | special_lw |
| 503 | special_lw_step_f | special_lw |
| 504 | special_lw_step_b | special_lw |
| 505 | final_jump | final |
| 506 | final_fall | final |
| 507 | final_landing | final |
| 508 | final_air_end | final |
| 509 | final_hit | final |
| 510 | final2 | final |
| 511 | final2_fall | final |
| 512 | final2_landing | final |
| 513 | final2_air_end | final |

### ken

No table of its own; the game reuses `ryu`'s table (`kinds.STATUS_BASE`).

| id | name | group |
| --- | --- | --- |
| 481 | attack_near | attack |
| 482 | attack_command1 | attack |
| 483 | attack_command2 | attack |
| 484 | turn_auto | move |
| 485 | squat_turn_auto | move |
| 486 | walk_back | move |
| 487 | walk_brake_back | move |
| 488 | miss_foot_back | special |
| 489 | dash_back | move |
| 490 | turn_run_back | move |
| 491 | special_n_command | special_n |
| 492 | special_n2_command | special_n |
| 493 | special_s_loop | special_s |
| 494 | special_s_end | special_s |
| 495 | special_s_command | special_s |
| 496 | special_hi_jump | special_hi |
| 497 | special_hi_fall | special_hi |
| 498 | special_hi_landing | special_hi |
| 499 | special_air_hi_end | special_hi |
| 500 | special_hi_command | special_hi |
| 501 | special_lw_attack | special_lw |
| 502 | special_lw_attack_turn | special_lw |
| 503 | special_lw_step_f | special_lw |
| 504 | special_lw_step_b | special_lw |
| 505 | final_jump | final |
| 506 | final_fall | final |
| 507 | final_landing | final |
| 508 | final_air_end | final |
| 509 | final_hit | final |
| 510 | final2 | final |
| 511 | final2_fall | final |
| 512 | final2_landing | final |
| 513 | final2_air_end | final |

### cloud

| id | name | group |
| --- | --- | --- |
| 481 | special_s2 | special_s |
| 482 | special_s3 | special_s |
| 483 | special_hi2 | special_hi |
| 484 | special_hi2_fall | special_hi |
| 485 | special_hi2_landing | special_hi |
| 486 | special_lw_charge | special_lw |
| 487 | special_lw_end | special_lw |
| 488 | final_dash | final |
| 489 | final_dash_end | final |
| 490 | final_hit | final |
| 491 | final_move | final |
| 492 | final_attack | final |
| 493 | final_fall | final |
| 494 | final_end | final |
| 495 | final2 | final |
| 496 | final2_dash | final |
| 497 | final2_dash_end | final |
| 498 | final2_hit | final |
| 499 | final2_move | final |
| 500 | final2_attack | final |
| 501 | final2_fall | final |
| 502 | final2_end | final |

### kamui

| id | name | group |
| --- | --- | --- |
| 481 | special_n_hold | special_n |
| 482 | special_n_shoot | special_n |
| 483 | special_n_bite | special_n |
| 484 | special_s_jump_end | special_s |
| 485 | special_s_attack | special_s |
| 486 | special_s_attack_end | special_s |
| 487 | special_s_wall | special_s |
| 488 | special_s_wall_end | special_s |
| 489 | special_s_wall_attack_f | special_s |
| 490 | special_s_wall_attack_b | special_s |
| 491 | special_s_wall_jump | special_s |
| 492 | special_s_wall_attack_f_landing | special_s |
| 493 | special_s_wall_attack_b_landing | special_s |
| 494 | special_lw_hit | special_lw |
| 495 | final_ready | final |
| 496 | final_scene_entry | final |
| 497 | final_scene_attack | final |
| 498 | final_scene_attack_wait | final |
| 499 | final_end | final |

### bayonetta

| id | name | group |
| --- | --- | --- |
| 481 | attack_air_f | attack_air |
| 482 | batwithin | special |
| 483 | special_lw_batwithin | special_lw |
| 484 | special_n_charge | special_n |
| 485 | special_n_fire | special_n |
| 486 | special_n_end | special_n |
| 487 | special_s_hold_end | special_s |
| 488 | special_air_s_u | special_s |
| 489 | special_air_s_d | special_s |
| 490 | special_air_s_d_hit | special_s |
| 491 | special_air_s_d_landing | special_s |
| 492 | special_air_s_wall_end | special_s |
| 493 | special_hi_jump | special_hi |
| 494 | final_start | final |
| 495 | final_scene01 | final |
| 496 | final_end | final |
| 497 | final_end_after | final |

### inkling

| id | name | group |
| --- | --- | --- |
| 481 | special_n_shoot | special_n |
| 482 | special_n_end | special_n |
| 483 | special_s_walk | special_s |
| 484 | special_s_walk_turn | special_s |
| 485 | special_s_dash | special_s |
| 486 | special_s_run | special_s |
| 487 | special_s_run_turn | special_s |
| 488 | special_s_stop_wall | special_s |
| 489 | special_s_end | special_s |
| 490 | special_s_jump_end | special_s |
| 491 | special_hi_jump | special_hi |
| 492 | special_hi_rot | special_hi |
| 493 | special_hi_stop_ceil | special_hi |
| 494 | special_hi_fall | special_hi |
| 495 | special_lw_throw | special_lw |
| 496 | special_lw_empty | special_lw |
| 497 | charge_ink_start | special |
| 498 | charge_ink | special |
| 499 | charge_ink_end | special |

### ridley

| id | name | group |
| --- | --- | --- |
| 481 | special_n_charge | special_n |
| 482 | special_n_shoot | special_n |
| 483 | special_n_failure | special_n |
| 484 | special_s_failure | special_s |
| 485 | special_s_catch | special_s |
| 486 | special_s_fall | special_s |
| 487 | special_s_fall_jump | special_s |
| 488 | special_s_drag | special_s |
| 489 | special_s_drag_f | special_s |
| 490 | special_s_drag_wall | special_s |
| 491 | special_s_drag_cliff | special_s |
| 492 | special_s_drag_jump | special_s |
| 493 | special_s_cut | special_s |
| 494 | special_hi_hover | special_hi |
| 495 | special_hi_charge_start | special_hi |
| 496 | special_hi_charge_f | special_hi |
| 497 | special_hi_charge_b | special_hi |
| 498 | special_hi_charge_hi | special_hi |
| 499 | special_hi_charge_lw | special_hi |
| 500 | special_hi_stop_ceil | special_hi |
| 501 | special_hi_stop_wall | special_hi |
| 502 | special_hi_landing | special_hi |
| 503 | special_hi_end | special_hi |
| 504 | special_lw_finish | special_lw |
| 505 | final_dash | final |
| 506 | final_dash_end | final |
| 507 | final_ready | final |
| 508 | final_scene01 | final |
| 509 | final_scene02 | final |
| 510 | final_scene03 | final |
| 511 | final_scene04 | final |
| 512 | final_scene05 | final |
| 513 | final_end | final |

### simon

| id | name | group |
| --- | --- | --- |
| 481 | attack_lw32 | attack |
| 482 | attack_lw32_landing | attack |
| 483 | attack_hold_start | attack |
| 484 | attack_hold | attack |
| 485 | attack_hold_end | attack |
| 486 | special_s2 | special_s |
| 487 | final_ready | final |
| 488 | final_scene01 | final |
| 489 | final_scene02 | final |
| 490 | final_scene03 | final |
| 491 | final_end | final |

### richter

No table of its own; the game reuses `simon`'s table (`kinds.STATUS_BASE`).

| id | name | group |
| --- | --- | --- |
| 481 | attack_lw32 | attack |
| 482 | attack_lw32_landing | attack |
| 483 | attack_hold_start | attack |
| 484 | attack_hold | attack |
| 485 | attack_hold_end | attack |
| 486 | special_s2 | special_s |
| 487 | final_ready | final |
| 488 | final_scene01 | final |
| 489 | final_scene02 | final |
| 490 | final_scene03 | final |
| 491 | final_end | final |

### krool

| id | name | group |
| --- | --- | --- |
| 481 | special_n_suction | special_n |
| 482 | special_n_loop | special_n |
| 483 | special_n_end | special_n |
| 484 | special_n_swallow | special_n |
| 485 | special_n_spit | special_n |
| 486 | special_s_throw | special_s |
| 487 | special_s_catch | special_s |
| 488 | special_s_failure | special_s |
| 489 | special_s_get | special_s |
| 490 | special_hi_start | special_hi |
| 491 | special_hi | special_hi |
| 492 | special_hi_air_end | special_hi |
| 493 | special_hi_fall | special_hi |
| 494 | special_hi_landing | special_hi |
| 495 | special_lw_hit | special_lw |
| 496 | special_lw_turn | special_lw |
| 497 | final_dash | final |
| 498 | final_dash_end | final |
| 499 | final_ready | final |
| 500 | final_scene01 | final |
| 501 | final_scene02 | final |
| 502 | final_scene03 | final |
| 503 | final_scene04 | final |
| 504 | final_end | final |

### shizue

| id | name | group |
| --- | --- | --- |
| 516 | special_s_start | special_s |
| 517 | special_s_reel | special_s |
| 518 | special_s_hook | special_s |
| 519 | special_s_hit | special_s |
| 520 | special_s_catch_wait | special_s |
| 521 | special_s_cut | special_s |
| 522 | special_s_throw | special_s |
| 523 | special_s_pickup | special_s |
| 524 | special_s_end | special_s |
| 525 | special_lw_set | special_lw |
| 526 | special_lw_failure | special_lw |
| 527 | special_lw_fire | special_lw |

### gaogaen

| id | name | group |
| --- | --- | --- |
| 481 | special_s_throw | special_s |
| 482 | special_s_shoulder | special_s |
| 483 | special_s_lariat | special_s |
| 484 | special_s_failure | special_s |
| 485 | special_s_end | special_s |
| 486 | special_hi_turn | special_hi |
| 487 | special_hi_fall | special_hi |
| 488 | special_hi_loop | special_hi |
| 489 | special_hi_end | special_hi |
| 490 | special_hi_bound | special_hi |
| 491 | special_lw_hit | special_lw |
| 492 | special_lw_turn | special_lw |
| 493 | final_dash | final |
| 494 | final_dash_end | final |
| 495 | final_ready | final |
| 496 | final_scene01 | final |
| 497 | final_scene02 | final |
| 498 | final_scene03 | final |
| 499 | final_end | final |

## Status groups

`idle`, `move`, `jump`, `fall`, `helpless`, `landing`, `shield`, `shield_break`, `dodge`, `air_dodge`, `attack`, `smash`, `attack_air`, `special_n`, `special_s`, `special_hi`, `special_lw`, `special`, `final`, `grab`, `throw`, `grabbed`, `hitstun`, `tumble`, `down`, `tech`, `ledge`, `ko`, `taunt`, `other`

## Stages

Layouts known to `ssbu_gym.stages.STAGES`; world coordinates match the fighters' `x`/`y`.
The live blast zones are in `state["blast"]`; `memory.schema` has fallback constants
(`FD_BLAST_LEFT` -240.0, `FD_BLAST_RIGHT` 240.0,
`FD_BLAST_TOP` 180.0, `FD_BLAST_BOTTOM` -140.0)
only for when the live bounds are unknown.

| name | floor_y | ledge_x | ledge_y | spawn_x | platforms | hazards |
| --- | --- | --- | --- | --- | --- | --- |
| end | 0.0 | 83.6 | -27.44 | 36.0 | - | False |

## Units

Fighter `vx`/`vy` are world units per **second**: `memory/gamestate.py` derives them as
`(x - previous_x) / dt` with `dt` in seconds (game frames / 60), and the velocity limit
in `gym_obs` is documented in units/second.

Projectile `vx`/`vy` are world units per **game frame**: `objects.py` divides the
position delta by the frame delta (`dt = frame - t.frame`), and
`state_schema.PROJECTILE` says "per game frame".

The two are therefore different units. The code states no conversion other than
`rules.GAME_FPS` = 60 frames per second.
