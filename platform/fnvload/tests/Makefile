# Host unit tests for the platform-neutral Pip-Boy, top-screen UI and physics
# logic.  The 3DS build does not use this Makefile.
#
#   make -C platform/fnvload/tests run
#
# Requires a host C compiler (gcc/clang).  The 3DS toolchain cannot run these
# tests because they produce a host executable.
CC ?= cc
CFLAGS ?= -std=gnu11 -O1 -g -Wall -Wextra -Wno-unused-parameter -DPIPBOY_HOST
PIPBOY_SRC := test_pipboy.c \
       ../game_pause.c ../game_state.c ../save_format.c ../save_player.c ../pipboy_state.c ../pipboy_input.c \
       ../pipboy_settings.c ../pipboy_notify.c ../pipboy_inventory.c \
       ../pipboy_map.c ../pipboy_data.c ../pipboy_theme.c ../pipboy_draw.c \
       ../pipboy_text.c ../pipboy_assets.c ../quest.c \
       ../ui_font_data.c ../ui_icon_data.c
PIPBOY_HDR := $(wildcard ../pipboy*.h ../game_pause.h ../game_state.h ../save_player.h ../save_format.h)
TOP_SRC := test_top_ui.c ../game_pause.c ../pipboy_theme.c \
       ../top_ui.c ../top_ui_theme.c ../top_ui_text.c ../top_ui_draw.c \
       ../top_ui_crosshair.c ../top_ui_prompt.c ../top_ui_feedback.c \
       ../top_ui_status.c ../top_ui_markers.c ../top_ui_dialogue.c \
       ../top_ui_fps.c ../top_ui_assets.c ../ui_font_data.c ../ui_icon_data.c
TOP_HDR := $(wildcard ../top_ui*.h ../game_pause.h ../pipboy_theme.h \
       ../pipboy_types.h ../ui_assets.h)
PHYSICS_SRC := test_physics.c \
       ../physics.c ../physics_shapes.c ../physics_objects.c \
       ../physics_broadphase.c ../physics_solver.c ../physics_events.c \
       ../physics_interaction.c ../physics_projectiles.c ../physics_save.c \
       ../physics_debug.c
PHYSICS_HDR := $(wildcard ../physics*.h ../pipboy_types.h)
SAVE_SRC := test_save.c ../save_format.c ../save_player.c \
       ../save_inventory.c ../save_world.c ../save_quests.c ../save_physics.c \
       ../save_metadata.c ../save_game.c ../save_debug.c ../save_npc.c \
       ../save_gameplay.c ../game_state.c
SAVE_HDR := $(wildcard ../save*.h ../game_state.h ../pipboy_types.h)
NPC_SRC := test_npc.c ../npc.c ../hitbox.c ../save_npc.c ../save_format.c
NPC_HDR := $(wildcard ../npc.h ../hitbox.h ../save*.h ../pipboy_types.h)
HITBOX_SRC := test_hitbox.c ../hitbox.c
HITBOX_HDR := ../hitbox.h ../pipboy_types.h
PERF_SRC := test_perf.c ../perf_report.c
PERF_HDR := ../perf_report.h ../pipboy_types.h
SORT_SRC := test_render_sort.c ../render_sort.c
SORT_HDR := ../render_sort.h ../pipboy_types.h
TEXB_SRC := test_tex_budget.c ../tex_budget.c
TEXB_HDR := ../tex_budget.h ../pipboy_types.h
LOD_SRC := test_lod_select.c ../lod_select.c
LOD_HDR := ../lod_select.h ../pipboy_types.h
TIER_SRC := test_cell_tier.c ../cell_tier.c
TIER_HDR := ../cell_tier.h
COMBAT_SRC := test_combat.c ../item.c ../combat.c ../inventory_runtime.c \
       ../game_state.c ../save_player.c ../save_format.c ../pipboy_inventory.c
COMBAT_HDR := $(wildcard ../item.h ../combat.h ../inventory_runtime.h \
       ../game_state.h ../save_player.h ../save_format.h \
       ../pipboy_inventory.h ../pipboy_types.h)
LOOT_SRC := test_loot.c ../loot.c
LOOT_HDR := ../loot.h ../pipboy_types.h
QUEST_SRC := test_quest.c ../quest.c ../game_state.c ../save_format.c \
       ../save_player.c
QUEST_HDR := $(wildcard ../quest.h ../game_state.h ../save*.h \
       ../pipboy_types.h)
EFFECTS_SRC := test_effects.c ../effects.c
EFFECTS_HDR := ../effects.h ../pipboy_types.h
AUDIO_SRC := test_audio.c ../audio_mix.c
AUDIO_HDR := ../audio_mix.h
DIALOGUE_SRC := test_dialogue.c ../dialogue.c ../gameplay.c ../script_vm.c ../script_host.c ../pipboy_draw.c \
       ../pipboy_text.c ../pipboy_theme.c ../ui_font_data.c
DIALOGUE_HDR := ../dialogue.h ../gameplay.h ../script_*.h ../pipboy_draw.h ../pipboy_text.h \
       ../pipboy_theme.h ../pipboy_input.h ../pipboy_types.h ../ui_assets.h
CAMERA_SRC := test_dialogue_camera.c ../dialogue_camera.c
CAMERA_HDR := ../dialogue_camera.h
DETAIL_SRC := test_character_detail.c ../character_detail.c ../character_set.c ../character.c
DETAIL_HDR := ../character_detail.h ../character_set.h ../character.h
METRICS_SRC := test_dialogue_metrics.c ../dialogue_metrics.c
METRICS_HDR := ../dialogue_metrics.h
VOICE_SRC := test_dialogue_voice.c ../dialogue_voice.c
VOICE_HDR := ../dialogue_voice.h
CHARACTER_SRC := test_character.c ../character.c
CHARACTER_HDR := ../character.h ../pipboy_types.h
CHARSET_SRC := test_character_set.c ../character_set.c ../character.c
CHARSET_HDR := ../character_set.h ../character.h ../pipboy_types.h
OCCL_SRC := test_occlusion.c ../occlusion.c
OCCL_HDR := ../occlusion.h ../pipboy_types.h
VALIDATE_SRC := test_f3m_validate.c ../f3m_validate.c
VALIDATE_HDR := ../f3m_validate.h
SCRIPT_SRC := test_script_vm.c ../script_vm.c
SCRIPT_HDR := $(wildcard ../script_*.h)
GAMEPLAY_SRC := test_gameplay.c ../gameplay.c ../script_vm.c ../script_host.c
GAMEPLAY_HDR := $(wildcard ../gameplay.h ../script_*.h)

all: test_pipboy test_top_ui test_physics test_save test_npc test_perf \
     test_render_sort test_tex_budget test_lod_select test_cell_tier \
     test_combat test_loot test_quest test_effects test_audio test_dialogue \
     test_dialogue_camera test_character_detail test_dialogue_metrics \
     test_dialogue_voice \
     test_character test_character_set test_hitbox test_occlusion \
     test_f3m_validate test_script_vm test_gameplay

test_pipboy: $(PIPBOY_SRC) $(PIPBOY_HDR)
	$(CC) $(CFLAGS) -I.. $(PIPBOY_SRC) -lm -o $@

test_top_ui: $(TOP_SRC) $(TOP_HDR)
	$(CC) $(CFLAGS) -I.. $(TOP_SRC) -lm -o $@

test_physics: $(PHYSICS_SRC) $(PHYSICS_HDR)
	$(CC) $(CFLAGS) -I.. $(PHYSICS_SRC) -lm -o $@

test_save: $(SAVE_SRC) $(SAVE_HDR)
	$(CC) $(CFLAGS) -I.. $(SAVE_SRC) -lm -o $@

test_npc: $(NPC_SRC) $(NPC_HDR)
	$(CC) $(CFLAGS) -I.. $(NPC_SRC) -lm -o $@

test_hitbox: $(HITBOX_SRC) $(HITBOX_HDR)
	$(CC) $(CFLAGS) -I.. $(HITBOX_SRC) -lm -o $@

test_perf: $(PERF_SRC) $(PERF_HDR)
	$(CC) $(CFLAGS) -I.. $(PERF_SRC) -lm -o $@

test_render_sort: $(SORT_SRC) $(SORT_HDR)
	$(CC) $(CFLAGS) -I.. $(SORT_SRC) -lm -o $@

test_tex_budget: $(TEXB_SRC) $(TEXB_HDR)
	$(CC) $(CFLAGS) -I.. $(TEXB_SRC) -lm -o $@

test_lod_select: $(LOD_SRC) $(LOD_HDR)
	$(CC) $(CFLAGS) -I.. $(LOD_SRC) -lm -o $@

test_cell_tier: $(TIER_SRC) $(TIER_HDR)
	$(CC) $(CFLAGS) -I.. $(TIER_SRC) -lm -o $@

test_combat: $(COMBAT_SRC) $(COMBAT_HDR)
	$(CC) $(CFLAGS) -I.. $(COMBAT_SRC) -lm -o $@

test_loot: $(LOOT_SRC) $(LOOT_HDR)
	$(CC) $(CFLAGS) -I.. $(LOOT_SRC) -lm -o $@

test_quest: $(QUEST_SRC) $(QUEST_HDR)
	$(CC) $(CFLAGS) -I.. $(QUEST_SRC) -lm -o $@

test_effects: $(EFFECTS_SRC) $(EFFECTS_HDR)
	$(CC) $(CFLAGS) -I.. $(EFFECTS_SRC) -lm -o $@

test_audio: $(AUDIO_SRC) $(AUDIO_HDR)
	$(CC) $(CFLAGS) -I.. $(AUDIO_SRC) -lm -o $@

test_dialogue: $(DIALOGUE_SRC) $(DIALOGUE_HDR)
	$(CC) $(CFLAGS) -I.. $(DIALOGUE_SRC) -lm -o $@

test_dialogue_camera: $(CAMERA_SRC) $(CAMERA_HDR)
	$(CC) $(CFLAGS) -I.. $(CAMERA_SRC) -lm -o $@

test_character_detail: $(DETAIL_SRC) $(DETAIL_HDR)
	$(CC) $(CFLAGS) -I.. $(DETAIL_SRC) -lm -o $@

test_dialogue_metrics: $(METRICS_SRC) $(METRICS_HDR)
	$(CC) $(CFLAGS) -I.. $(METRICS_SRC) -lm -o $@

test_dialogue_voice: $(VOICE_SRC) $(VOICE_HDR)
	$(CC) $(CFLAGS) -I.. $(VOICE_SRC) -lm -o $@

test_character: $(CHARACTER_SRC) $(CHARACTER_HDR)
	$(CC) $(CFLAGS) -I.. $(CHARACTER_SRC) -lm -o $@

test_character_set: $(CHARSET_SRC) $(CHARSET_HDR)
	$(CC) $(CFLAGS) -I.. $(CHARSET_SRC) -lm -o $@

test_occlusion: $(OCCL_SRC) $(OCCL_HDR)
	$(CC) $(CFLAGS) -I.. $(OCCL_SRC) -lm -o $@

test_f3m_validate: $(VALIDATE_SRC) $(VALIDATE_HDR)
	$(CC) $(CFLAGS) -I.. $(VALIDATE_SRC) -lm -o $@

test_script_vm: $(SCRIPT_SRC) $(SCRIPT_HDR)
	$(CC) $(CFLAGS) -I.. $(SCRIPT_SRC) -lm -o $@

test_gameplay: $(GAMEPLAY_SRC) $(GAMEPLAY_HDR)
	$(CC) $(CFLAGS) -I.. $(GAMEPLAY_SRC) -lm -o $@

run: test_pipboy test_top_ui test_physics test_save test_npc test_perf \
     test_render_sort test_tex_budget test_lod_select test_cell_tier \
     test_combat test_loot test_quest test_effects test_audio test_dialogue \
     test_dialogue_camera test_character_detail test_dialogue_metrics \
     test_dialogue_voice \
     test_character test_character_set test_hitbox test_occlusion \
     test_f3m_validate test_script_vm test_gameplay
	./test_pipboy
	./test_top_ui
	./test_physics
	./test_save
	./test_npc
	./test_perf
	./test_render_sort
	./test_tex_budget
	./test_lod_select
	./test_cell_tier
	./test_combat
	./test_loot
	./test_quest
	./test_effects
	./test_audio
	./test_dialogue
	./test_dialogue_camera
	./test_character_detail
	./test_dialogue_metrics
	./test_dialogue_voice
	./test_character
	./test_character_set
	./test_hitbox
	./test_occlusion
	./test_f3m_validate
	./test_script_vm
	./test_gameplay

clean:
	rm -f test_pipboy test_pipboy.exe test_top_ui test_top_ui.exe \
	      test_physics test_physics.exe test_save test_save.exe \
	      test_npc test_npc.exe test_perf test_perf.exe \
	      test_render_sort test_render_sort.exe \
	      test_tex_budget test_tex_budget.exe \
	      test_lod_select test_lod_select.exe \
	      test_cell_tier test_cell_tier.exe \
	      test_combat test_combat.exe \
	      test_loot test_loot.exe test_quest test_quest.exe \
	      test_effects test_effects.exe 	      test_dialogue test_dialogue.exe \
	      test_dialogue_camera test_dialogue_camera.exe \
	      test_character_detail test_character_detail.exe \
	      test_dialogue_metrics test_dialogue_metrics.exe \
	      test_dialogue_voice test_dialogue_voice.exe \
	      test_character test_character.exe \
	      test_hitbox test_hitbox.exe \
	      test_occlusion test_occlusion.exe \
	      test_script_vm test_script_vm.exe \
	      test_gameplay test_gameplay.exe gameplay_test.g6m \
	      dialogue_fixture.g6m \
	      pipboy_test.cfg pipboy_bad.cfg
	rm -rf save_test_out character_set_test_out

.PHONY: all run clean