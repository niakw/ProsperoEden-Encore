// SPDX-License-Identifier: GPL-3.0-or-later
// What the launcher screens ask of the app, answered from the console: the games folder,
// the settings file, Eden's metadata reader.
#pragma once

#include "pe/ui/services.hpp"

#include <mutex>
#include <string>
#include <vector>

class EdenServices final : public pe::ui::Services {
public:
    // launch_error: why the game chosen last time did not start (empty: nothing to report).
    explicit EdenServices(std::string launch_error);

    pe::ui::Home home() override;
    pe::ui::Home home(const std::atomic<bool>* cancel) override;
    std::string clock() override;
    std::string profile_avatar() override;
    unsigned controllers() override;
    std::string version() override;

    std::vector<pe::ui::Game> games() override;
    std::vector<pe::ui::Game> games(const std::atomic<bool>* cancel) override;
    pe::ui::Game enrich_game_media(pe::ui::Game game) override;
    pe::ui::Game cached_game_media(pe::ui::Game game) override;
    pe::ui::Game enrich_home_icon(pe::ui::Game game, const std::atomic<bool>* cancel) override;
    pe::ui::Game enrich_library_cover(pe::ui::Game game, const std::atomic<bool>* cancel) override;
    pe::ui::Game enrich_game_media(pe::ui::Game game, const std::atomic<bool>* cancel) override;
    std::string exact_game_size(const std::string& file, const std::atomic<bool>* cancel) override;
    pe::ui::BoxArt box_art(std::uint64_t title_id, bool second_generation = false) override;
    std::string game_path(const std::string& file) override;
    bool game_exists(const std::string& file) override;
    bool game_storage_available() override;
    void arm_safe_launch() override;
    bool docked(std::uint64_t title_id) override;
    bool docked_for_scan(std::uint64_t title_id, const pe::ui::Preferences& snapshot) override;
    bool set_docked(std::uint64_t title_id, bool docked) override;
    pe::ui::GameSettings game_settings(std::uint64_t title_id) override;
    bool set_game_settings(std::uint64_t title_id, const pe::ui::GameSettings& settings) override;

    pe::ui::Preferences preferences() override;
    bool set_preferences(const pe::ui::Preferences& preferences) override;
    bool has_lossless_dll() const override;
    bool has_dlssnr_dll() const override;
    pe::ui::AppUpdateInfo check_app_update(const std::string& current) override;
    std::function<pe::ui::AppUpdateInfo()> detached_app_update_task(const std::string& current) override;
    std::function<pe::ui::AppUpdateInstallResult()>
    detached_app_update_install_task(const pe::ui::AppUpdateInfo& candidate) override;
    std::function<Eden::Multiplayer::RoomDirectory()> detached_room_directory_task() override;
    std::function<Eden::Multiplayer::RoomActionResult()>
    detached_room_action_task(Eden::Multiplayer::RoomAction action,
                              const Eden::Multiplayer::PublicRoom& room) override;
    bool room_connected() const override;
    bool room_hosting() const override;
    std::vector<std::string> wallpapers() override;
    std::string wallpaper_path(const std::string& file) override;
    std::string daily_wallpaper() override;
    std::string daily_wallpaper_caption(const std::string& path, int language) override;
    const std::vector<std::string>& resolution_labels() override;
    const std::vector<std::string>& resolution_keys() override;
    const std::vector<std::string>& filter_labels() override;
    const std::vector<std::string>& anti_aliasing_labels() override;
    const std::vector<std::string>& performance_profile_labels() override;
    const std::vector<std::string>& language_labels() override;
    std::string language_region(int language) override;
    std::string setup_details() override;
    bool log_sharing_available() const override;
    pe::ui::DiagnosticsInfo diagnostics() override;
    pe::ui::DiagnosticsInfo diagnostics(const std::atomic<bool>* cancel) override;
    bool clear_shader_caches(std::string* message) override;

    bool folders(const std::string& directory, std::vector<std::string>* names) override;
    pe::ui::FolderInfo folder_info(const std::string& directory) override;
    std::string files_folder() override;
    std::string saved_files_folder() override;
    std::string default_files_folder() override;
    bool set_files_folder(const std::string& directory) override;
    int filesystem_access() override;

    bool save_transfer_available() override;
    pe::ui::SaveSource save_import_source(std::uint64_t title_id) override;
    bool save_import(std::uint64_t title_id, std::string* message) override;
    bool save_export(std::uint64_t title_id, std::string* message) override;

    std::vector<pe::ui::Mod> mods(std::uint64_t title_id) override;
    bool set_mod_enabled(std::uint64_t title_id, const std::string& name, bool enabled) override;
    bool mods_enabled(std::uint64_t title_id) override;
    bool set_mods_enabled(std::uint64_t title_id, bool enabled) override;
    std::string mods_folder(std::uint64_t title_id) override;
    bool make_mods_folder(std::uint64_t title_id) override;

    bool load_image(const std::string& path, pe::gfx::Image* image) override;
    bool load_display_image(const std::string& path, pe::gfx::Image* image,
                            int target_pixels) override;

private:
    std::string launch_error_;
    std::string setup_; // what is missing from keys and firmware; empty when ready
    // These depend on the active launcher catalog. They belong to this service instance rather
    // than process-global statics so an in-process language restart rebuilds every translated label.
    std::vector<std::string> resolution_labels_;
    std::vector<std::string> resolution_keys_;
    std::vector<std::string> filter_labels_;
    std::vector<std::string> anti_aliasing_labels_;
    std::vector<std::string> performance_profile_labels_;
    std::vector<std::string> language_labels_;
    std::mutex bridge_; // Eden's metadata reader keeps state between calls: one caller at a time
};
