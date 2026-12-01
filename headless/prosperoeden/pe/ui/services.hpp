// ProsperoEden - What the launcher screens ask of the application.
// Copyright (C) 2026 BlackBearReloaded
// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include "pe/gfx/image.hpp"
#include "button_mapping.h"
#include "encore_overrides_generated.h"
#include "encore_texture_profiles.h"
#include "room_directory.hpp"

#include <array>
#include <atomic>
#include <cstdint>
#include <functional>
#include <string>
#include <utility>
#include <vector>

namespace pe::ui
{

// One pressed button (a first press, or a repeat of a held direction or shoulder button).
enum class Key : std::uint8_t
{
    cross,
    circle,
    square,
    triangle,
    options,
    l1,
    r1,
    up,
    down,
    left,
    right,
    l2, // Library jacket: zoom out
    r2, // Library jacket: zoom in
};

// Button mapping shared with the runtime: guest button -> physical DualSense button.
using ButtonMapping = Eden::ButtonMapping;
inline constexpr int kGameButtons = Eden::kGameButtons;
inline constexpr int kPadButtons = Eden::kPadButtons;
inline constexpr ButtonMapping kDefaultMapping = Eden::kDefaultMapping;
inline constexpr ButtonMapping kPlayStationMapping = Eden::kPlayStationMapping;
inline constexpr ButtonMapping kSwitchMapping = Eden::kSwitchMapping;
inline const ButtonMapping& base_mapping_for_layout(int layout) { return Eden::BaseMappingForLayout(layout); }
inline bool mapping_is_custom(const ButtonMapping& mapping, int layout) { return Eden::MappingIsCustom(mapping, layout); }
inline ButtonMapping assign_button(ButtonMapping mapping, int game, int pad) {
    return Eden::Assign(mapping, game, pad);
}
inline constexpr const char* kGameButtonNames[kGameButtons] = {
    "A", "B", "X", "Y", "L", "R", "ZL", "ZR", "+", "-", "Left stick", "Right stick"};
inline constexpr const char* kPadButtonNames[kPadButtons] = {
    "Cross", "Circle", "Square", "Triangle", "L1", "R1", "L2", "R2", "L3", "R3",
    "Options", "Create", "Touchpad"};

// Cached retail-case artwork. Each face is independent: a real back is never inferred
// from a front icon or promotional screenshot. Empty means not available locally.
struct BoxArt
{
    std::string front;
    std::string back;
    std::string spine; // optional FLAT printed spine scan; shell stays native 3D
};

// A game file in the games folder.
struct Game
{
    std::string name;
    std::string format; // "NSP" or "XCI"
    std::string size;   // "1.2 GB"
    std::string file;   // its name in the games folder
    std::string cover;  // square icon path; empty without cover art
    std::string box_front; // original flat front, from async cached retail scans
    std::string box_back;  // original flat back, never a pre-rendered 3D case
    std::string hero;   // cached 16:9 Nlib banner; empty => use first screenshot/cover
    std::vector<std::string> screenshots; // up to three cached Nlib gameplay screenshots
    int max_players = 0; // Nlib maximum local players; 0 when unknown/offline
    bool artwork_changed = false; // async refresh replaced one or more files
    bool artwork_deferred = false; // icon worker missed per-title lock; retry shortly
    unsigned case_artwork_changed = 0; // bit 0 front, bit 1 back, bit 2 spine; only successful replacements
    std::string intro;
    std::string description;
    std::string publisher;
    std::string developer;
    std::string release_date;
    std::string categories;
    std::uint64_t title_id = 0;
    std::string addons;        // "Update 1.2.0, 2 DLC"; empty without either
    std::string addons_short;  // the same where there is little room: "v1.2.0, 2 DLC"
    std::string language;      // the language the game will use
    std::string language_note; // set when that is not the chosen one
    // Its mods, and how many of them are switched on. The launcher counts them (Services::mods)
    // when it takes the list and whenever they change. With the game's Mods switch off
    // (Services::mods_enabled) none is on.
    int mods = 0;
    int mods_on = 0;
    bool mods_enabled = true;
    bool docked = true; // effective mode precomputed on library worker; no settings I/O on D-pad
    // Nlib artwork is complete per title (icon, banner, all advertised screens).
    // No title-specific source or performance override is attached to Game.
    // Icon-only request: the previous cached path failed actual GPU decoding.
    bool artwork_rejected = false;
    std::string box_spine{}; // worker-resolved path for exact texture invalidation
};

struct Recent
{
    std::string file;
    std::string title;
    std::string cover;
    std::string hero; // cached Nlib banner; empty => screenshot/cover fallback
    std::string screenshot; // first cached Nlib screenshot
    int max_players = 0; // Nlib maximum local players; 0 when unknown/offline
    std::string intro;
    std::string description; // detailed, title-keyed Nlib text for the Hero
    std::uint64_t title_id = 0;
    std::string addons;
    std::string language;
    std::string tile_icon{}; // canonical Nlib icon, distinct from ROM/retail cover fallback
};

// The home screen's content.
struct Home
{
    bool setup_ready = false;
    std::string status;    // a setup or launch problem; empty when there is none
    bool launch_failed = false; // the status is about the game that just failed to start
    std::string last_file; // the last game played; empty before the first one
    bool last_exists = false;
    std::string last_title;
    std::string last_caption;
    bool last_caption_warning = false; // the caption says what is wrong with the game
    std::string last_cover;
    std::string last_hero; // cached Nlib banner; empty => last_screenshot/last_cover
    std::string last_screenshot;
    int last_max_players = 0; // Nlib maximum local players; 0 when unknown/offline
    std::string last_intro;
    std::string last_description;
    // What the last game comes with, when it can be started: its title ID, its update and DLC
    // (as Game::addons) and the language it will use. Its mods are counted by the launcher.
    std::uint64_t last_title_id = 0;
    std::string last_addons;
    std::string last_language;
    int last_mods = 0;
    int last_mods_on = 0;
    std::vector<Recent> recents; // at most seven
    std::string system_status;
};

// R21: official stable-release metadata, and explicit-consent installation
// only when a verified candidate and independent native helper both exist.
struct AppUpdateInfo {
    enum class State { not_checked, up_to_date, incompatible, newer_uninstallable, available, offline };
    State state = State::not_checked;
    std::string installed_version;
    std::string latest_version;
    std::string summary;
    std::string notes; // bounded official release notes, never executable content
    // Only populated by strict official release metadata validation. These
    // fields are display/data, not permission to replace app files.
    std::string package_name;
    std::string package_path;
    std::string package_sha256;
    std::uint64_t package_bytes = 0;
};
struct AppUpdateInstallResult {
    bool applying = false;
    std::string message;
};

struct Preferences
{
    bool hud = false;
    int volume = 100; // game volume, 0-100
    bool mute = false;
    bool detailed_logging = false;
    int renderer = 1; // 0 OpenGL, 1 Vulkan
    int resolution = 4; // Recommended: 1.25x
    int filter = Eden::EncoreOverrides::kGeneralProfiles[1].filter; // FSR 1
    int fsr_sharpness = Eden::EncoreOverrides::kGeneralProfiles[1].fsr_sharpness;
    int anti_aliasing = Eden::EncoreOverrides::kGeneralProfiles[1].anti_aliasing;
    int texture_anisotropy = Eden::EncoreTextureProfiles::ForTitle(0,1); // 4x
    int refresh = 0; // the output while a game runs: 0 60 Hz, 1 120 Hz
    int frame_generation = 0; // 0 Off, 1 MihawkGen, 2 FSR3, 3 LSFG
    int neural_mode = 0; // OFF by default; RDNA2 pending validation
    int neural_model = 0; // 0 Original, 1 Compact; staged only
    int neural_strength = 100; // 0..100% staged, not yet rendered
    int output = 1;  // Recommended: 1440p
    int performance_profile = 1; // 0 Minimum, 1 Recommended, 2 High, 3 Ultra, 4 Custom
    int controller_layout = 0; // 0 PlayStation, 1 Switch; custom status derives from mapping
    ButtonMapping mapping = kPlayStationMapping;
    bool vibration = true;
    int vibration_strength = 100;
    int stick_deadzone = 8;
    int language = 0;
    int menu_volume = 70; // launcher sounds, 0-100
    // Accessibility: how the launcher itself is shown (theme.hpp, Look).
    bool large_text = false;
    bool high_contrast = false;
    bool reduce_motion = false;
    int ui_theme = 0; // 0 Encore (default), 1 Switch
    int color_palette = 0; // 0 Neon, 1 Non-Neon, 2 Dark, 3 Light
    int accent_color = 0; // Default, Ocean, Emerald, Amber, Rose
    int background_style = 0; // 0 Auto, 1 Artwork, 2 Solid, 3 Gradient, 4 Image, 5 Daily
    int logo_choice = 0; // 0 auto, 1 Neon, 2 Non-Neon, 3 White, 4 Dark
    bool glow_enabled = true;
    int glow_strength = 100; // 0..100
    std::uint32_t background_color = 0x121824u;
    std::uint32_t background_color2 = 0x263d59u;
    int background_overlay = 20; // 0..80, applies to images
    int panel_opacity = 50; // 0..100, visual boxes only
    bool background_animate = true;
    int background_fit = 0; // 0 cover, 1 contain
    bool show_game_background = true; // preserve current hero background default
    std::string wallpaper_file; // validated basename, never arbitrary path
    bool check_updates_on_start = true; // metadata-only; persisted opt-out honored
    // Append only: preserve the established aggregate initialization order.
    bool share_standard_logs = false;
    bool share_advanced_logs = false;
};

// One game's overrides; -1 uses Settings > Video.
struct GameSettings
{
    int console_mode = -1; // -1 follows authored profile/default, 0 Handheld, 1 Docked
    int renderer = -1;
    int output = -1;
    int resolution = -1;
    int filter = -1;
    int fsr_sharpness = -1;
    int anti_aliasing = -1;
    int texture_anisotropy = -1; // -1 follows global
    int refresh = -1;
    int frame_generation = -1;
    int neural_mode = -1; // -1 inherits global; NR off by default
    int neural_model = -1; // -1 inherits global
    int neural_strength = -1; // -1 inherits global
    int performance_profile = -1;
    int controller_layout = -1; // -1 follows global, 0 PlayStation, 1 Switch
    bool own_mapping = false;
    ButtonMapping mapping = kPlayStationMapping;
};

// A mod of one game, from the game files folder's mods/<title ID>/.
struct Mod
{
    std::string name;    // its folder's name
    std::string kind;    // what it is made of: "Patch", "Files", "Cheats"
    bool enabled = true; // used when the game starts
};

// Where a save to import was found, in the game files folder.
enum class SaveSource : std::uint8_t
{
    none,
    folder,  // save-import/<title ID>/, copied by hand
    ryujinx, // ryujinx/, a Ryujinx data folder
};

// What a folder holds, for Settings > Game files. Counts are -1 without the subfolder.
struct FolderInfo
{
    bool keys = false;
    int firmware = -1; // Flat and family NCA file count, not firmware validity.
    bool firmware_ready = false; // NCA, extracted or ZIP in a recognized family folder.
    std::string firmware_detail; // Format per Switch generation, not a guessed NCA count.
    int games = -1;
};

struct DiagnosticsInfo
{
    std::string filesystem;
    std::string free_space;
    std::string used_space;
    std::string total_space;
    std::string shader_caches;
    std::string logs;
    std::string data_path;
    std::string storage_root; // actual selected Encore root; not a claim about physical SSD capacity
    std::uint64_t free_bytes = 0;
    std::uint64_t total_bytes = 0;
    std::uint64_t shader_cache_bytes = 0;
};

class Services
{
  public:
    virtual ~Services() = default;

    // ---- home ----
    virtual Home home() = 0;
    // A native recent-game metadata walk can be long; prevent teardown
    // from waiting for entries that have not yet been inspected.
    virtual Home home(const std::atomic<bool>* cancel) {
        if (cancel && cancel->load(std::memory_order_acquire)) return {};
        return home();
    }
    virtual std::string clock() = 0;   // "14:05"
    // Optional read-only image for the console's foreground user.
    // Never queries an online account and never creates/modifies profile data.
    // Native provider may return an absolute path; host previews use the fallback.
    virtual std::string profile_avatar() { return {}; }
    // The players (bit 0 is player 1) whose controller is connected right now.
    virtual unsigned controllers()
    {
        return 1u;
    }
    virtual std::string version() = 0; // compiler's RNNN (not package R1)

    // ---- library ----
    virtual std::vector<Game> games() = 0; // reads every game file: slow
    // Optional cooperative cancellation of native metadata enumeration when a
    // game launches. Other providers keep the original API and behavior.
    virtual std::vector<Game> games(const std::atomic<bool>* cancel) {
        if (cancel && cancel->load(std::memory_order_acquire)) return {};
        return games();
    }
    // Enrich one already-scanned game lazily (Nlib on native builds). The default is a no-op so
    // host/preview services stay deterministic and offline.
    virtual Game enrich_game_media(Game game) { return game; }
    // Bounded local header probes: refresh a launch snapshot even while
    // background network enrichment has not finished publishing it.
    virtual Game cached_game_media(Game game) { return game; }
    // Visible Home icons only; no retail scan, banner or screenshot request.
    virtual Game enrich_home_icon(Game game, const std::atomic<bool>*) { return game; }
    // Visible Library jackets only: fetch/cache the authentic front face.
    // No Nlib metadata, back/spine, screenshots, addon scan or size walk.
    virtual Game enrich_library_cover(Game game, const std::atomic<bool>* cancel) {
        if (cancel && cancel->load(std::memory_order_acquire)) return game;
        return game;
    }
    // Cancel Nlib work that has not started by the time a title launches;
    // in-flight HTTPS requests still complete naturally before teardown.
    virtual Game enrich_game_media(Game game, const std::atomic<bool>* cancel) {
        if (cancel && cancel->load(std::memory_order_acquire)) return game;
        return enrich_game_media(std::move(game));
    }
    // Expensive recursive size measurement for extracted titles. This is a
    // separate cancellable worker so case/screens/media never wait on a 9-23 GB RomFS walk.
    virtual std::string exact_game_size(const std::string&, const std::atomic<bool>*) { return {}; }
    // Resolve locally cached, user-supplied retail-case artwork by title ID.
    // Never requests an API or blocks gameplay startup on a network call.
    virtual BoxArt box_art(std::uint64_t, bool second_generation = false) {
        (void)second_generation;
        return {};
    }
    // The value the launcher hands back to start a game.
    virtual std::string game_path(const std::string &file) = 0;
    // Cheap presence check used while the launcher is open.
    virtual bool game_exists(const std::string &) { return true; }
    // Keep cached titles when the ROM storage root itself is unavailable.
    virtual bool game_storage_available() { return true; }
    // Arms a one-shot conservative launch profile. Native builds override this; host/preview
    // services may safely leave it as a no-op.
    virtual void arm_safe_launch() {}
    virtual bool docked(std::uint64_t title_id) = 0;
    // Called only by the asynchronous catalog worker. Its preference snapshot
    // is read ONCE for the library, not once per highlighted/installed game.
    // Host previews that do not override this retain their existing behavior.
    virtual bool docked_for_scan(std::uint64_t title_id, const Preferences&) {
        return docked(title_id);
    }
    virtual bool set_docked(std::uint64_t title_id, bool docked) = 0;
    virtual GameSettings game_settings(std::uint64_t title_id) = 0;
    virtual bool set_game_settings(std::uint64_t title_id, const GameSettings &settings) = 0;

    // ---- settings ----
    virtual Preferences preferences() = 0;
    virtual bool set_preferences(const Preferences &preferences) = 0;
    // Nonblocking metadata-only check for a user-owned LSFG shader source.
    // The actual Vulkan loader performs full PE and shader validation.
    virtual bool has_lossless_dll() const { return false; }
    // Metadata-only user DLL discovery: never load a PE in the UI.
    // Native importer validates Original weights before GPU allocation.
    virtual bool has_dlssnr_dll() const { return false; }
    // Called only by the launcher background worker. Native implementation
    // consults official stable GitHub Releases (never games/firmware updates).
    virtual AppUpdateInfo check_app_update(const std::string& current) {
        return {AppUpdateInfo::State::incompatible, current, {},
                "Updates unavailable on this host.", {}, {}, {}, {}, 0};
    }
    // A task returned here MUST NOT capture Services or Launcher. The
    // background worker may outlive both during game admission/shutdown.
    virtual std::function<AppUpdateInfo()> detached_app_update_task(const std::string& current) {
        return [current]() -> AppUpdateInfo {
            return {AppUpdateInfo::State::incompatible, current, {},
                    "Updates unavailable on this host.", {}, {}, {}, {}, 0};
        };
    }

    // The user explicitly confirms an install after an official stable
    // release check. The independent job never captures UI/Services.
    virtual std::function<AppUpdateInstallResult()>
    detached_app_update_install_task(const AppUpdateInfo&) {
        return [] { return AppUpdateInstallResult{
            false, "Native PS5 update installer unavailable."}; };
    }
    // R14: separate, read-only public room discovery task. Worker MUST be
    // self-contained and must not capture a launcher or service object.
    // Join/host/leave are explicit user actions, always performed on a
    // worker. Tasks own their arguments: they never capture a UI or Services.
    virtual std::function<Eden::Multiplayer::RoomActionResult()>
    detached_room_action_task(Eden::Multiplayer::RoomAction,
                              const Eden::Multiplayer::PublicRoom& = {}) {
        return [] { return Eden::Multiplayer::RoomActionResult{
            false, "Network room transport is unavailable."}; };
    }
    virtual bool room_connected() const { return false; }
    virtual bool room_hosting() const { return false; }
    virtual std::function<Eden::Multiplayer::RoomDirectory()> detached_room_directory_task() {
        return [] {
            return Eden::Multiplayer::RoomDirectory{{},
                "Public room discovery is unavailable in this build."};
        };
    }

    // Names only; imported images are stored under the app-owned wallpaper folder.
    virtual std::vector<std::string> wallpapers() { return {}; }
    virtual std::string wallpaper_path(const std::string&) { return {}; }
    // Offline/cache-backed daily release wallpaper; no requests from draw().
    virtual std::string daily_wallpaper() { return {}; }
    // Metadata is looked up on the same worker, NEVER in render().
    virtual std::string daily_wallpaper_caption(const std::string&, int) { return {}; }

    virtual const std::vector<std::string> &resolution_labels() = 0; // "1x (native)"
    virtual const std::vector<std::string> &resolution_keys() = 0;   // "1x"
    virtual const std::vector<std::string> &filter_labels() = 0;
    virtual const std::vector<std::string> &anti_aliasing_labels() = 0;
    virtual const std::vector<std::string> &performance_profile_labels() = 0;
    virtual const std::vector<std::string> &language_labels() = 0;
    virtual std::string language_region(int language) = 0;
    virtual std::string setup_details() = 0;
    // Fail closed until the verified HTTPS collector and consent notice are installed.
    virtual bool log_sharing_available() const { return false; }
    virtual DiagnosticsInfo diagnostics() { return {}; }
    // Optional cooperative cancellation for lengthy native cache/log walks.
    // Host/preview implementations retain their original behavior.
    virtual DiagnosticsInfo diagnostics(const std::atomic<bool>* cancel) {
        if (cancel && cancel->load(std::memory_order_acquire)) return {};
        return diagnostics();
    }
    virtual bool clear_shader_caches(std::string *message)
    {
        if (message) *message = "Unavailable";
        return false;
    }

    // ---- game files ----
    // The subfolder names of a folder; false when it cannot be opened.
    virtual bool folders(const std::string &directory, std::vector<std::string> *names) = 0;
    virtual FolderInfo folder_info(const std::string &directory) = 0;
    virtual std::string files_folder() = 0;       // in use by this process
    virtual std::string saved_files_folder() = 0; // used from the next start; empty when none
    virtual std::string default_files_folder() = 0;
    virtual bool set_files_folder(const std::string &directory) = 0;
    virtual int filesystem_access() = 0; // 0: the whole filesystem

    // ---- save transfer: a game's save in from, or out to, a folder (not in every build) ----
    virtual bool save_transfer_available()
    {
        return false;
    }
    // What there is to import for the game.
    virtual SaveSource save_import_source(std::uint64_t)
    {
        return SaveSource::none;
    }
    // Each returns whether it was done, with what to tell the player in message.
    virtual bool save_import(std::uint64_t, std::string *)
    {
        return false;
    }
    virtual bool save_export(std::uint64_t, std::string *)
    {
        return false;
    }

    // ---- mods: patches, replacement files and cheats the player added for a game ----
    virtual std::vector<Mod> mods(std::uint64_t)
    {
        return {};
    }
    virtual bool set_mod_enabled(std::uint64_t, const std::string &, bool)
    {
        return false;
    }
    // One switch for all of a game's mods (the Library's Mods switch), on unless turned off. The
    // mods keep their own switches behind it.
    virtual bool mods_enabled(std::uint64_t)
    {
        return true;
    }
    virtual bool set_mods_enabled(std::uint64_t, bool)
    {
        return false;
    }
    // Where a game's mods go, as the player would write it: "mods/0100.../".
    virtual std::string mods_folder(std::uint64_t)
    {
        return {};
    }
    // Makes that folder; false when it cannot be made.
    virtual bool make_mods_folder(std::uint64_t)
    {
        return false;
    }

    // ---- images ----
    virtual bool load_image(const std::string &path, gfx::Image *image) = 0;
    // Runtime cover workers know the display bucket; non-WebP and host
    // preview implementations may continue to decode at source size.
    virtual bool load_display_image(const std::string &path, gfx::Image *image,
                                    int target_pixels) {
        (void)target_pixels;
        return load_image(path, image);
    }
};

} // namespace pe::ui
