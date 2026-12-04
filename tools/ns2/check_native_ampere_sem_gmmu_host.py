#!/usr/bin/env python3
"""G10: exercise live Ampere GMMU admission using the shared Vulkan fixture."""
from check_native_ampere_sem_real_vulkan_host import run

if __name__ == "__main__":
    run("admission")
