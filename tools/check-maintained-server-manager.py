#!/usr/bin/env python3
"""Exact normal/DEV parity and unique source selection for retired G17/G18."""
from pathlib import Path
root = Path(__file__).resolve().parents[1]
pinned = root / "vendor/sources/eden/src/core/hle/service"
active = root / "vendor/encore-active/eden/src/core/hle/service"
cmake = (root / "headless/CMakeLists.txt").read_text()
def once(source: str, old: str, new: str) -> str:
    assert source.count(old) == 1, ("pinned input changed", old[:80])
    return source.replace(old, new)
header = once((pinned / "server_manager.h").read_text(), "    Result LoopProcess();", "    void RequestStop();\n    Result LoopProcess();")
header_shutdown = once(
    header,
    "    Result LoopProcess();\n    void StartAdditionalHostThreads",
    "    Result LoopProcess();\n    void SkipLoop();\n    void StartAdditionalHostThreads",
)
header_shutdown = once(
    header_shutdown,
    "    std::stop_source m_stop_source{};\n",
    "    std::stop_source m_stop_source{};\n    bool m_loop_skipped{};\n",
)
header_dev = once(header, "    Mutex m_selection_mutex;", "    Mutex m_selection_mutex;\n    std::string m_eden_names;")
assert (active / "server_manager.h").read_text() == header_shutdown
assert (active / "server_manager_dev.h").read_text() == header_dev
before = "ServerManager::~ServerManager() {\n    // Signal stop.\n    m_stop_source.request_stop();\n    m_wakeup_event->Signal(m_system.Kernel());"
after = "void ServerManager::RequestStop() {\n    m_stop_source.request_stop();\n    m_wakeup_event->Signal(m_system.Kernel());\n}\n\nServerManager::~ServerManager() {\n    RequestStop();"
server = once((pinned / "server_manager.cpp").read_text(), before, after)
server_shutdown = once(
    server,
    "ServerManager::~ServerManager() {\n"
    "    RequestStop();\n\n"
    "    // Wait for processing to stop.\n"
    "    m_stopped.Wait();\n"
    "    m_threads.clear();",
    "ServerManager::~ServerManager() {\n"
    "    m_stop_source.request_stop();\n"
    "    if (!m_loop_skipped) {\n"
    "        m_wakeup_event->Signal(m_system.Kernel());\n"
    "        m_stopped.Wait();\n"
    "    }\n"
    "    m_threads.clear();",
)
server_shutdown = once(
    server_shutdown,
    "Result ServerManager::LoopProcess() {\n"
    "    SCOPE_EXIT {\n"
    "        m_stopped.Set();\n"
    "    };",
    "Result ServerManager::LoopProcess() {\n"
    "    SCOPE_EXIT {\n"
    "        // Additional host workers may still be handling a request whose\n"
    "        // service state lives on the caller's stack. Join them before this\n"
    "        // outer loop returns and lets that state destruct.\n"
    "        m_threads.clear();\n"
    "        m_stopped.Set();\n"
    "    };",
)
server_shutdown = once(
    server_shutdown,
    "void ServerManager::LinkToDeferredList(MultiWaitHolder* holder) {",
    "void ServerManager::SkipLoop() {\n"
    "    m_stop_source.request_stop();\n"
    "    m_wakeup_event->Signal(m_system.Kernel());\n"
    "    m_threads.clear();\n"
    "    m_loop_skipped = true;\n"
    "}\n\n"
    "void ServerManager::LinkToDeferredList(MultiWaitHolder* holder) {",
)
server_dev = "#include <chrono>\n#include <cstdio>\n" + server
patches = [["    // Add the new server to sm: and get the moved server port.\n    Kernel::KServerPort* server_port{};","    // Add the new server to sm: and get the moved server port.\n    Kernel::KServerPort* server_port{};\n    m_eden_names += service_name + \" \";"],["    // Create a new port.\n    auto* port = Kernel::KPort::Create(m_system.Kernel());","    // Create a new port.\n    auto* port = Kernel::KPort::Create(m_system.Kernel());\n    m_eden_names += service_name + \" \";"],["ServerManager::~ServerManager() {\n    RequestStop();","ServerManager::~ServerManager() {\n    RequestStop();\n    const auto eden_t0 = std::chrono::steady_clock::now();"],["    m_stopped.Wait();\n    m_threads.clear();","    m_stopped.Wait();\n    const auto eden_t1 = std::chrono::steady_clock::now();\n    m_threads.clear();\n    const auto eden_t2 = std::chrono::steady_clock::now();"],["    // Clean up sessions.","    const auto eden_t3 = std::chrono::steady_clock::now();\n    size_t eden_sessions = 0;\n    // Clean up sessions."],["        delete session;\n    }\n\n    // Close wakeup event.","        delete session;\n        ++eden_sessions;\n    }\n    const auto eden_t4 = std::chrono::steady_clock::now();\n\n    // Close wakeup event."],["        // Write event is owned by ServiceManager\n    }\n}","        // Write event is owned by ServiceManager\n    }\n    const auto eden_t5 = std::chrono::steady_clock::now();\n    const auto eden_span = [](auto a, auto b) { return std::chrono::duration<double, std::milli>(b - a).count(); };\n    if (eden_span(eden_t0, eden_t5) >= 10.0) {\n        std::fprintf(stderr, \"EDEN_SHUTDOWN_DTOR manager=%p services=%s stopped=%.1f threads=%.1f ports=%.1f sessions=%.1f n=%zu events=%.1f\\n\",\n                     static_cast<void*>(this), m_eden_names.c_str(), eden_span(eden_t0, eden_t1), eden_span(eden_t1, eden_t2),\n                     eden_span(eden_t2, eden_t3), eden_span(eden_t3, eden_t4), eden_sessions, eden_span(eden_t4, eden_t5));\n    }\n}"]]
assert len(patches) == 7
for original, replacement in patches:
    server_dev = once(server_dev, original, replacement)
# Preserve exact historical parity plus the reviewed native IPC transport change.
server_shutdown = once(server_shutdown, "    // Send the reply.\n    res = server_session->SendReplyHLE(m_system.Kernel(), service_res == IPC::ResultSessionClosed);", "#ifdef PS5_NATIVE\n    // A failed HLE publication is a transport result, not a successful reply.\n    res = server_session->SendReplyHLE(m_system.Kernel(), service_res == IPC::ResultSessionClosed,\n                                      service_res);\n#else\n    // The generic host still selects the upstream kernel IPC implementation.\n    res = server_session->SendReplyHLE(m_system.Kernel(), service_res == IPC::ResultSessionClosed);\n#endif")
server_shutdown = once(server_shutdown, "    R_ASSERT(res);\n    R_ASSERT(service_res);\n\n    // We succeeded, so we can process future messages on this session.", "    R_ASSERT(res);\n#ifndef PS5_NATIVE\n    R_ASSERT(service_res);\n#endif\n\n    // The transport result was delivered to the client; the session remains usable.")
# Registration errors must return before creating a port holder; ASSERT is soft.
server_shutdown = once(server_shutdown, "    R_ASSERT(m_system.ServiceManager().RegisterService(std::addressof(server_port), service_name,\n                                                       max_sessions, handler_factory));", "    // RegisterService can fail (e.g. duplicate names). A soft assertion\n    // must not publish a null port into the server's synchronization list.\n    R_TRY(m_system.ServiceManager().RegisterService(std::addressof(server_port), service_name,\n                                                    max_sessions, handler_factory));")
assert (active / "server_manager.cpp").read_text() == server_shutdown
assert cmake.count("target_compile_definitions(core PRIVATE EDEN_NATIVE_SHARED_NS2_STPL_OWNER=1)") == 2
assert (active / "server_manager_dev.cpp").read_text() == server_dev
assert "EDEN_SHUTDOWN_DTOR" in server_dev
assert "EDEN_SHUTDOWN_DTOR" not in server
assert cmake.count('configure_file("${EDEN_MAINTAINED_SERVER_HEADER}"') == 1
assert cmake.count('list(APPEND core_sources "${EDEN_MAINTAINED_SERVER_SOURCE}")') == 1
assert cmake.count('list(REMOVE_ITEM core_sources hle/service/server_manager.cpp)') == 1
assert 'set(EDEN_MAINTAINED_SERVER_HEADER "${EDEN_MAINTAINED_SERVER_ROOT}/server_manager_dev.h")' not in cmake
assert 'set(EDEN_MAINTAINED_SERVER_SOURCE "${EDEN_MAINTAINED_SERVER_ROOT}/server_manager_dev.cpp")' not in cmake
assert 'set(EDEN_MAINTAINED_SERVER_HEADER "${EDEN_MAINTAINED_SERVER_ROOT}/server_manager.h")' in cmake
assert 'set(EDEN_MAINTAINED_SERVER_SOURCE "${EDEN_MAINTAINED_SERVER_ROOT}/server_manager.cpp")' in cmake
assert 'set_property(SOURCE "${EDEN_MAINTAINED_SERVER_SOURCE}" TARGET_DIRECTORY core\n        APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")' in cmake
assert 'write_derived("${PORT_BUILD_DIR}/include/${server_header}"' not in cmake
assert 'write_derived("${PORT_BUILD_DIR}/server_manager.cpp"' not in cmake
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/hle/service/server_manager.cpp"' not in cmake
print("ENCORE_SERVER_MANAGER_PARITY_PASS G17=retired G18=retired native_selected=standard dev_source=reviewed")
