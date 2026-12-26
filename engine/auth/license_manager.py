"""
License and Hardware Binding Manager.
Handles license key management and hardware fingerprint generation.
"""

import hashlib
import platform
import subprocess
from typing import Optional


def get_hardware_fingerprint() -> str:
    """
    Generate hardware fingerprint for the current machine.
    
    Returns:
        Hardware fingerprint (SHA256 hash)
    """
    components = []
    
    try:
        # Windows: Get CPU ID
        if platform.system() == "Windows":
            try:
                result = subprocess.run(
                    ['wmic', 'cpu', 'get', 'ProcessorId'],
                    capture_output=True,
                    text=True, encoding="utf-8", errors="replace",
                    timeout=5
                )
                if result.returncode == 0:
                    lines = result.stdout.strip().split('\n')
                    if len(lines) > 1:
                        cpu_id = lines[1].strip()
                        if cpu_id:
                            components.append(cpu_id)
            except Exception:
                pass
            
            # Windows: Get motherboard serial number
            try:
                result = subprocess.run(
                    ['wmic', 'baseboard', 'get', 'SerialNumber'],
                    capture_output=True,
                    text=True, encoding="utf-8", errors="replace",
                    timeout=5
                )
                if result.returncode == 0:
                    lines = result.stdout.strip().split('\n')
                    if len(lines) > 1:
                        board_serial = lines[1].strip()
                        if board_serial:
                            components.append(board_serial)
            except Exception:
                pass
            
            # Windows: Get MAC address (first network adapter)
            try:
                result = subprocess.run(
                    ['getmac', '/fo', 'csv', '/nh'],
                    capture_output=True,
                    text=True, encoding="utf-8", errors="replace",
                    timeout=5
                )
                if result.returncode == 0:
                    lines = result.stdout.strip().split('\n')
                    if lines and lines[0]:
                        mac = lines[0].split(',')[0].strip('"')
                        if mac and mac != "N/A":
                            components.append(mac)
            except Exception:
                pass
        
        # Linux/Mac: Alternative methods
        else:
            # Try to get machine-id (Linux)
            try:
                with open('/etc/machine-id', 'r') as f:
                    machine_id = f.read().strip()
                    if machine_id:
                        components.append(machine_id)
            except Exception:
                pass
            
            # Try to get CPU info
            try:
                result = subprocess.run(
                    ['uname', '-m'],
                    capture_output=True,
                    text=True, encoding="utf-8", errors="replace",
                    timeout=5
                )
                if result.returncode == 0:
                    arch = result.stdout.strip()
                    if arch:
                        components.append(arch)
            except Exception:
                pass
    
    except Exception:
        pass
    
    # Fallback: Use platform information
    if not components:
        components.append(platform.node())  # Hostname
        components.append(platform.machine())  # Machine type
        components.append(platform.processor())  # Processor
    
    # Combine and hash
    combined = '|'.join(components)
    fingerprint = hashlib.sha256(combined.encode()).hexdigest()
    return fingerprint


def hash_license_key(license_key: str) -> str:
    """
    Hash a license key for storage.
    
    Args:
        license_key: Plain text license key
        
    Returns:
        Hashed license key (SHA256)
    """
    return hashlib.sha256(license_key.encode()).hexdigest()


def verify_license_key_hash(license_key: str, stored_hash: str) -> bool:
    """
    Verify a license key against stored hash.
    
    Args:
        license_key: Plain text license key
        stored_hash: Stored hash value
        
    Returns:
        True if match, False otherwise
    """
    computed_hash = hash_license_key(license_key)
    return computed_hash == stored_hash
