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
       ../pipboy_map.c ../pipboy_data.c ../pipboy_theme.c ../pipboy_draw.c
PIPBOY_HDR := $(wildcard ../pipboy*.h ../game_pause.h ../game_state.h ../save_player.h ../save_format.h)
TOP_SRC := test_top_ui.c ../game_pause.c ../pipboy_theme.c \
       ../top_ui.c ../top_ui_theme.c ../top_ui_text.c ../top_ui_draw.c \
       ../top_ui_crosshair.c ../top_ui_prompt.c ../top_ui_feedback.c \
       ../top_ui_status.c ../top_ui_markers.c ../top_ui_dialogue.c \
       ../top_ui_assets.c
TOP_HDR := $(wildcard ../top_ui*.h ../game_pause.h ../pipboy_theme.h \
       ../pipboy_types.h ../pipboy_font_data.h)
PHYSICS_SRC := test_physics.c \
       ../physics.c ../physics_shapes.c ../physics_objects.c \
       ../physics_broadphase.c ../physics_solver.c ../physics_events.c \
       ../physics_interaction.c ../physics_projectiles.c ../physics_save.c \
       ../physics_debug.c
PHYSICS_HDR := $(wildcard ../physics*.h ../pipboy_types.h)
SAVE_SRC := test_save.c ../save_format.c ../save_player.c \
       ../save_inventory.c ../save_world.c ../save_quests.c ../save_physics.c \
       ../save_metadata.c ../save_game.c ../save_debug.c ../game_state.c
SAVE_HDR := $(wildcard ../save*.h ../game_state.h ../pipboy_types.h)

all: test_pipboy test_top_ui test_physics test_save

test_pipboy: $(PIPBOY_SRC) $(PIPBOY_HDR)
	$(CC) $(CFLAGS) -I.. $(PIPBOY_SRC) -lm -o $@

test_top_ui: $(TOP_SRC) $(TOP_HDR)
	$(CC) $(CFLAGS) -I.. $(TOP_SRC) -lm -o $@

test_physics: $(PHYSICS_SRC) $(PHYSICS_HDR)
	$(CC) $(CFLAGS) -I.. $(PHYSICS_SRC) -lm -o $@

test_save: $(SAVE_SRC) $(SAVE_HDR)
	$(CC) $(CFLAGS) -I.. $(SAVE_SRC) -lm -o $@

run: test_pipboy test_top_ui test_physics test_save
	./test_pipboy
	./test_top_ui
	./test_physics
	./test_save

clean:
	rm -f test_pipboy test_pipboy.exe test_top_ui test_top_ui.exe \
	      test_physics test_physics.exe test_save test_save.exe \
	      pipboy_test.cfg pipboy_bad.cfg
	rm -rf save_test_out

.PHONY: all run clean
