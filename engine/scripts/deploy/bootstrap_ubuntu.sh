#!/bin/bash
# OneTake MVP — Ubuntu Production Initial Bootstrap Script
# Run as root on a fresh Ubuntu 22.04/24.04 server
#
# Usage:
#   bash bootstrap_ubuntu.sh <GIT_REPO_URL>
#
# Example:
#   bash bootstrap_ubuntu.sh https://github.com/org/OneTakeMVP.git

set -euo pipefail

if [ $# -lt 1 ]; then
    echo "Usage: $0 <GIT_REPO_URL>"
    echo "Example: $0 https://github.com/org/OneTakeMVP.git"
    exit 1
fi

GIT_REPO_URL="$1"
SIQQIS_USER="onetake"
SIQQIS_HOME="/opt/onetake"
REPO_DIR="${SIQQIS_HOME}/repo"
VENV_DIR="${SIQQIS_HOME}/venv"
LOG_DIR="${SIQQIS_HOME}/logs"
DATA_DIR="${SIQQIS_HOME}/hot"
ENV_FILE="${SIQQIS_HOME}/.env.production"
BRANCH="main"

echo "============================================"
echo " OneTake MVP — Ubuntu Bootstrap"
echo "============================================"

# 1. System dependencies check
echo "[1/10] Checking system dependencies..."
for cmd in python3 git nginx curl systemctl; do
    if ! command -v "$cmd" &>/dev/null; then
        echo "ERROR: $cmd not found. Please run:"
        echo "  apt update && apt install -y python3.11 python3.11-venv nginx git curl"
        exit 1
    fi
done

# 2. Create system user
echo "[2/10] Creating system user '${SIQQIS_USER}'..."
if ! id -u "${SIQQIS_USER}" &>/dev/null; then
    useradd -r -s /bin/bash -d "${SIQQIS_HOME}" -m "${SIQQIS_USER}"
    echo "User '${SIQQIS_USER}' created."
else
    echo "User '${SIQQIS_USER}' already exists."
fi

# 3. Create directory structure
echo "[3/10] Creating directory structure..."
mkdir -p "${REPO_DIR}" "${VENV_DIR}" "${LOG_DIR}" "${DATA_DIR}"
mkdir -p /mnt/nas/onetake

# 4. Clone repository
echo "[4/10] Cloning repository from ${GIT_REPO_URL}..."
if [ -d "${REPO_DIR}/.git" ]; then
    echo "Repository already cloned. Updating..."
    cd "${REPO_DIR}"
    git fetch origin "${BRANCH}"
    git reset --hard "origin/${BRANCH}"
else
    git clone --branch "${BRANCH}" "${GIT_REPO_URL}" "${REPO_DIR}"
fi

# 5. Create Python virtual environment
echo "[5/10] Setting up Python virtual environment..."
python3 -m venv "${VENV_DIR}"
source "${VENV_DIR}/bin/activate"

# 6. Install Python dependencies
echo "[6/10] Installing Python dependencies..."
"${VENV_DIR}/bin/pip" install --upgrade pip setuptools wheel
"${VENV_DIR}/bin/pip" install -r "${REPO_DIR}/requirements.txt"
echo "Dependencies installed."

# 7. Install systemd unit files
echo "[7/10] Installing systemd unit files..."
SYSTEMD_DIR="/etc/systemd/system"
for unit in onetake-main.service onetake-kconsole.service onetake-domain@.service onetake.target; do
    if [ -f "${REPO_DIR}/deploy/systemd/${unit}" ]; then
        cp "${REPO_DIR}/deploy/systemd/${unit}" "${SYSTEMD_DIR}/${unit}"
        chmod 644 "${SYSTEMD_DIR}/${unit}"
        echo "Installed ${unit}"
    else
        echo "WARNING: ${unit} not found in deploy/systemd/"
    fi
done
systemctl daemon-reload

# 8. Install Nginx configuration
echo "[8/10] Installing Nginx configuration..."
if [ -f "${REPO_DIR}/deploy/nginx/onetake.conf" ]; then
    cp "${REPO_DIR}/deploy/nginx/onetake.conf" "/etc/nginx/sites-available/onetake"
    if [ ! -L "/etc/nginx/sites-enabled/onetake" ]; then
        ln -s "/etc/nginx/sites-available/onetake" "/etc/nginx/sites-enabled/onetake"
    fi
    echo "Nginx configuration installed."
else
    echo "WARNING: deploy/nginx/onetake.conf not found"
fi

# 9. Install git post-receive hook
echo "[9/10] Installing git post-receive hook..."
if [ -f "${REPO_DIR}/deploy/hooks/post-receive" ]; then
    cp "${REPO_DIR}/deploy/hooks/post-receive" "${REPO_DIR}/.git/hooks/post-receive"
    chmod 755 "${REPO_DIR}/.git/hooks/post-receive"
    echo "Post-receive hook installed."
else
    echo "WARNING: deploy/hooks/post-receive not found"
fi

# 10. Set ownership
echo "[10/10] Setting ownership to ${SIQQIS_USER}..."
chown -R "${SIQQIS_USER}:${SIQQIS_USER}" "${SIQQIS_HOME}" 2>/dev/null || true

echo ""
echo "============================================"
echo " Bootstrap complete!"
echo ""
echo "Next steps:"
echo "  1. Configure ${ENV_FILE}"
echo "     -> Copy template and set secrets"
echo "  2. Mount NAS storage:"
echo "     mount -t cifs ... /mnt/nas/onetake"
echo "  3. Start services:"
echo "     systemctl enable onetake.target"
echo "     systemctl start onetake.target"
echo "  4. Verify:"
echo "     curl http://127.0.0.1:8001/health"
echo "  5. Configure SSL:"
echo "     certbot --nginx -d onetake.yourdomain.com"
echo "============================================"
