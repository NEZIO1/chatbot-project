#!/bin/bash
# Helpers shared by the database VM scripts. Sourced, never run on its own.
# Runs on Container-Optimized OS, which has bash, curl, sed, tr, base64, blkid, mkfs.ext4
# and docker, but no jq, gcloud or gsutil. That is why Google APIs are called with curl
# and the metadata-server token, and JSON is picked apart with sed.

: "${CONFIG_FILE:=/etc/chatbot-db/config.env}"
set -a
# shellcheck disable=SC1090
. "${CONFIG_FILE}"
set +a

# Overridable only so the scripts can be tested against a fake server.
: "${METADATA_URL:=http://metadata.google.internal/computeMetadata/v1}"
: "${SECRETMANAGER_URL:=https://secretmanager.googleapis.com}"
: "${STORAGE_URL:=https://storage.googleapis.com}"

log() {
  echo "chatbot-db: $*" >&2
}

# retry <attempts> <delay-seconds> <command...>
retry() {
  local attempts=$1 delay=$2 n=1
  shift 2
  until "$@"; do
    if [ "${n}" -ge "${attempts}" ]; then
      log "giving up after ${n} attempts: $*"
      return 1
    fi
    log "attempt ${n} failed, retrying in ${delay}s: $*"
    n=$((n + 1))
    sleep "${delay}"
  done
}

# Short-lived OAuth token of the VM service account, from the metadata server.
access_token() {
  local token
  token="$(curl -fsS -H 'Metadata-Flavor: Google' \
    "${METADATA_URL}/instance/service-accounts/default/token" \
    | sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p')"
  [ -n "${token}" ] || return 1
  printf '%s' "${token}"
}

# auth_curl <token> <curl args...>
# The Authorization header goes in through stdin (-H @-), so the token never shows up
# in the process list.
auth_curl() {
  local token=$1
  shift
  printf 'Authorization: Bearer %s\n' "${token}" | curl -fsS -H @- "$@"
}

# Writes the database password from Secret Manager to ${PASSWORD_FILE} (a tmpfs path,
# mode 0400). The secret value is base64 in the API response, in payload.data.
fetch_db_password() {
  local token data
  token="$(access_token)" || { log "could not get a metadata token"; return 1; }
  data="$(auth_curl "${token}" "${SECRETMANAGER_URL}/v1/${PASSWORD_SECRET}/versions/latest:access" \
    | tr -d '\n' \
    | sed -n 's/.*"data" *: *"\([^"]*\)".*/\1/p')" || { log "secret access failed"; return 1; }
  [ -n "${data}" ] || { log "secret response has no payload.data"; return 1; }

  rm -f "${PASSWORD_FILE}.tmp"
  # umask 277 makes the new file mode 0400. The tr only guards against the url-safe
  # base64 alphabet: the API returns the standard one.
  if ! ( umask 277; printf '%s' "${data}" | tr '_-' '/+' | base64 -d > "${PASSWORD_FILE}.tmp" ); then
    rm -f "${PASSWORD_FILE}.tmp"
    log "could not decode the secret payload"
    return 1
  fi
  [ -s "${PASSWORD_FILE}.tmp" ] || { rm -f "${PASSWORD_FILE}.tmp"; log "decoded password is empty"; return 1; }
  mv -f "${PASSWORD_FILE}.tmp" "${PASSWORD_FILE}"
}

# ensure_filesystem <device>
# Creates an ext4 filesystem only on a disk that is really blank. This is the one step
# that can destroy data, so it needs two signals: blkid finds no signature at all (exit
# code 2) AND the first MiB is all zeros, which is how GCE hands out a new disk. A disk
# with a damaged superblock has no signature but is not zeros, so it is left alone and
# the unit fails loudly instead of wiping it.
ensure_filesystem() {
  local dev=$1 rc=0 i
  for i in $(seq 1 30); do
    [ -e "${dev}" ] && break
    sleep 2
  done
  [ -e "${dev}" ] || { log "device ${dev} not found"; return 1; }

  blkid -p "${dev}" > /dev/null 2>&1 || rc=$?
  case "${rc}" in
    0) ;;
    2)
      if [ -n "$(head -c 1048576 "${dev}" | tr -d '\0' | head -c 1)" ]; then
        log "${dev} has no filesystem signature but is not blank, refusing to format"
        return 1
      fi
      log "blank disk ${dev}, creating ext4"
      mkfs.ext4 -q -m 0 -E lazy_itable_init=0,lazy_journal_init=0,discard "${dev}"
      ;;
    *)
      log "blkid exited with ${rc} on ${dev}, refusing to format"
      return 1
      ;;
  esac
}

# Mounts the data disk on ${DATA_DIR} if it is not mounted yet.
mount_data_disk() {
  mkdir -p "${DATA_DIR}"
  if ! grep -qs " ${DATA_DIR} " /proc/mounts; then
    ensure_filesystem "${DATA_DISK_DEVICE}"
    # noexec/nosuid/nodev: the disk only holds Postgres data files.
    mount -o discard,nodev,nosuid,noexec "${DATA_DISK_DEVICE}" "${DATA_DIR}"
  fi
}
