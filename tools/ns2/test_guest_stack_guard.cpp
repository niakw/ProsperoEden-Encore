// SPDX-License-Identifier: GPL-3.0-or-later
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include "core/arm/dynarmic/guest_stack_guard.h"

static void check(bool value, const char* why) {
    if (!value) {
        std::fprintf(stderr, "NS2 guest stack guard FAIL: %s\n", why);
        std::exit(1);
    }
}

int main() {
    using Core::GuestStackGuard::MayTouchGuard;
    constexpr std::uint64_t sp = 0x10fc8ab000ULL;
    check(MayTouchGuard(sp, 16, sp), "pre-index store at the exhausted stack base is near SP");
    check(MayTouchGuard(sp - 16, 16, sp), "post-index store just below SP is near SP");
    check(MayTouchGuard(sp + 0x1000, 8, sp), "access just above SP stays in the window");
    check(MayTouchGuard(sp - 0x10000, 8, sp), "window boundary below SP is included");
    check(!MayTouchGuard(sp - 0x10001, 8, sp), "far access below SP skips the guard probe");
    check(!MayTouchGuard(0, 8, sp), "low-address write is never a stack guard access");
    check(!MayTouchGuard(sp, 0x10001, sp), "oversized access skips the bounded probe");
    check(!MayTouchGuard(~std::uint64_t{0} - 3, 8, sp), "wrapping access is rejected");
    std::puts("GUEST_STACK_GUARD_PASS boundary=1 low_address=1 overflow=1");
}
