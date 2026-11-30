#!/usr/bin/env bash
# nano-sync.sh — mirror the NAS music library onto the Echo Nano's SD card.
#
#   * Lossless files (FLAC, WAV, AIFF, ALAC, APE, WavPack) -> MP3 V0
#   * MP3 / AAC files are copied without re-encoding; Ogg / Opus as they are
#   * Tags are kept; all cover art is left off (the player can't show it)
#   * Only new or changed tracks are processed on each run
#   * Anything in the skip list is left off the card (and removed if it's there)
#   * Tracks deleted from the NAS are removed from the card
#   * The NAS is only ever read, never written to
#
# Usage:
#   ./nano-sync.sh            do the sync
#   ./nano-sync.sh --dry-run  show what would happen, change nothing
#
# Settings can be overridden with environment variables, e.g.
#   JOBS=8 ./nano-sync.sh

set -euo pipefail

SRC="${SRC:-/mnt/music}"
DEST="${DEST:-/run/media/harry/Nano}"
SKIP_FILE="${SKIP_FILE:-$HOME/.config/nano-sync/skip.txt}"
JOBS="${JOBS:-$(nproc)}"
TRACK_LIMIT=8192   # Echo Nano's maximum number of tracks

DRY_RUN=0
case "${1:-}" in
  -n|--dry-run) DRY_RUN=1 ;;
  "") ;;
  *) echo "Usage: $0 [--dry-run]" >&2; exit 2 ;;
esac

die() { echo "error: $*" >&2; exit 1; }

# ---------------------------------------------------------------- checks
command -v ffmpeg  >/dev/null || die "ffmpeg isn't installed (sudo pacman -S ffmpeg)"
command -v ffprobe >/dev/null || die "ffprobe isn't installed (it comes with ffmpeg)"
# Refuse to run unless both are real mounts, so an unmounted share can
# never be mistaken for an empty library and wipe the card.
mountpoint -q "$SRC"  || die "$SRC isn't mounted — mount the NAS Music share first"
mountpoint -q "$DEST" || die "$DEST isn't mounted — insert the SD card"

# ---------------------------------------------------------------- skip list
if [[ ! -f $SKIP_FILE ]]; then
  mkdir -p "$(dirname "$SKIP_FILE")"
  cat > "$SKIP_FILE" <<'EOF'
# nano-sync skip list — one pattern per line, matched against the path
# inside the Music share. * matches anything (including /).
# Lines starting with # are ignored.
#
# Square brackets are pattern characters, so use * in their place
# (or escape them as \[ and \]).
#
# Examples:
#   Pink Floyd/The Dark Side of the Moon (2011 Remaster)/*
#   Radiohead/*/Creep (Live*).flac
EOF
  echo "Created an empty skip list at $SKIP_FILE"
fi

SKIP=()
while IFS= read -r line || [[ -n $line ]]; do
  line="${line%$'\r'}"
  [[ -z "${line//[[:space:]]/}" || $line == \#* ]] && continue
  SKIP+=("$line")
done < "$SKIP_FILE"

is_skipped() {
  local p
  for p in "${SKIP[@]}"; do
    # shellcheck disable=SC2053  # unquoted on purpose: glob match
    [[ $1 == $p ]] && return 0
  done
  return 1
}

# exFAT can't store : ? " * < > | \ in names, or names ending in a dot or space.
# Fix those on the card copy only; sets REPLY.
sanitize() {
  local parts part out=""
  IFS=/ read -ra parts <<< "$1"
  for part in "${parts[@]}"; do
    part="${part//[:?\"*<>|\\]/_}"
    while [[ $part == *[.\ ] ]]; do part="${part%?}"; done
    [[ -z $part ]] && part="_"
    out+="${out:+/}$part"
  done
  REPLY=$out
}

# ---------------------------------------------------------------- worker
# Each worker prints one tab-separated line when it finishes:
#   <convert|copy|FAILED> <bytes written> <path or error>
work() {
  local action=$1 src=$2 dst=$3 dir tmp err
  dir=$(dirname "$dst")
  tmp="$dir/.part-$(basename "$dst")"
  fail() {
    rm -f -- "$tmp"
    err="${1//[$'\n\t']/ }"
    printf 'FAILED\t0\t%s (%s)\n' "$src" "${err:0:300}"
  }
  err=$(mkdir -p -- "$dir" 2>&1) || { fail "$err"; return 0; }
  case $action in
    convert)
      # Lossless -> MP3 V0, audio and tags only (no cover art)
      err=$(ffmpeg -nostdin -hide_banner -loglevel error -y -i "$src" \
              -map 0:a:0 -vn -c:a libmp3lame -q:a 0 \
              -map_metadata 0 -id3v2_version 3 -f mp3 "$tmp" 2>&1) \
        || { fail "$err"; return 0; } ;;
    strip-mp3|strip-m4a)
      # Already lossy: copy the audio untouched, drop any embedded cover art
      local fmt=mp3 extra=(-id3v2_version 3)
      [[ $action == strip-m4a ]] && { fmt=ipod; extra=(-movflags +faststart); }
      err=$(ffmpeg -nostdin -hide_banner -loglevel error -y -i "$src" \
              -map 0:a:0 -vn -c:a copy -map_metadata 0 "${extra[@]}" \
              -f "$fmt" "$tmp" 2>&1) \
        || { fail "$err"; return 0; } ;;
    copy)
      err=$(cp -- "$src" "$tmp" 2>&1) || { fail "$err"; return 0; } ;;
  esac
  err=$(mv -f -- "$tmp" "$dst" 2>&1) || { fail "$err"; return 0; }
  printf '%s\t%s\t%s\n' "$action" "$(stat -c %s -- "$dst")" "${dst#"$DEST"/}"
}
export -f work
export DEST

# ---------------------------------------------------------------- plan
echo "Scanning $SRC ..."
declare -A EXPECTED=()
TODO=()
tracks=0 skipped=0 uptodate=0

while IFS= read -r -d '' src; do
  rel="${src#"$SRC"/}"
  if is_skipped "$rel"; then skipped=$((skipped + 1)); continue; fi

  ext="${rel##*.}"; ext="${ext,,}"; base="${rel%.*}"
  is_track=1
  case $ext in
    flac|wav|aif|aiff|ape|wv)
      action=convert; out="$base.mp3" ;;
    m4a)
      codec=$(ffprobe -v error -select_streams a:0 -show_entries stream=codec_name \
                -of csv=p=0 "$src" 2>/dev/null || true)
      if [[ $codec == alac ]]; then action=convert; out="$base.mp3"
      else action=strip-m4a; out="$rel"; fi ;;
    mp3)
      action=strip-mp3; out="$rel" ;;
    aac|ogg|opus)
      action=copy; out="$rel" ;;
    *) continue ;;   # images, cue sheets, logs etc. stay off the card
  esac

  sanitize "$out"; out=$REPLY
  if [[ -n ${EXPECTED[$out]+x} ]]; then
    echo "warning: '$rel' would overwrite '$out' (two versions in one folder?), skipping it" >&2
    continue
  fi
  EXPECTED[$out]=1
  tracks=$((tracks + is_track))

  dst="$DEST/$out"
  if [[ -f $dst && ! $src -nt $dst ]]; then uptodate=$((uptodate + 1)); continue; fi
  TODO+=("$action" "$src" "$dst")
done < <(find "$SRC" -type f -not -name '.*' -print0 | sort -z)

(( ${#EXPECTED[@]} > 0 )) || die "found no music in $SRC — refusing to continue"

echo "Tracks for the card: $tracks  (up to date: $uptodate, to do: $(( ${#TODO[@]} / 3 )), skipped by skip list: $skipped)"
if (( tracks > TRACK_LIMIT )); then
  echo "warning: that's more than the player's $TRACK_LIMIT-track limit — add more to the skip list" >&2
fi

# ---------------------------------------------------------------- remove stale files
removed=0
while IFS= read -r -d '' f; do
  rel="${f#"$DEST"/}"
  [[ -n ${EXPECTED[$rel]+x} ]] && continue
  echo "remove: $rel"
  (( DRY_RUN )) || rm -f -- "$f"
  removed=$((removed + 1))
done < <(find "$DEST" -type f -not -path '*/System Volume Information/*' \
           \( -iname '*.mp3' -o -iname '*.m4a' -o -iname '*.aac' -o -iname '*.ogg' \
              -o -iname '*.opus' -o -iname 'cover.*' -o -iname 'folder.*' -o -iname 'front.*' \) \
           -print0)
(( DRY_RUN )) || find "$DEST" -mindepth 1 -type d -empty \
                   -not -path '*/System Volume Information*' -delete

# ---------------------------------------------------------------- convert / copy
failed=0
if (( DRY_RUN )); then
  for ((i = 0; i < ${#TODO[@]}; i += 3)); do
    echo "${TODO[i]}: ${TODO[i+2]#"$DEST"/}"
  done
  echo "Dry run — nothing was changed."
  exit 0
fi

fmt_time() {
  local s=$1
  if   (( s >= 3600 )); then printf '%dh %02dm' $((s / 3600)) $((s % 3600 / 60))
  elif (( s >= 60 ));   then printf '%dm %02ds' $((s / 60)) $((s % 60))
  else                       printf '%ds' "$s"
  fi
}

now_ms() { local t=${EPOCHREALTIME/[.,]/}; echo $(( t / 1000 )); }

total=$(( ${#TODO[@]} / 3 ))
done_n=0 bytes=0
start=$(now_ms)

if (( total > 0 )); then
  # On a terminal, show a single status line that updates in place.
  # If the output is redirected to a file, print one line per file instead.
  tty=0; [[ -t 1 ]] && tty=1
  cols=$(tput cols 2>/dev/null || echo 80)
  (( tty )) && printf '[0/%d] 0%% · starting…' "$total"

  while IFS=$'\t' read -r kind size rel; do
    done_n=$((done_n + 1))
    if [[ $kind == FAILED ]]; then
      failed=$((failed + 1))
      (( tty )) && printf '\r\033[K'
      echo "FAILED: $rel" >&2
    else
      bytes=$((bytes + size))
      (( tty )) || echo "$kind: $rel"
    fi

    el=$(( $(now_ms) - start )); (( el > 0 )) || el=1
    speed10=$(( bytes / el / 100 ))                       # MB/s × 10
    eta=$(( el * (total - done_n) / done_n / 1000 ))      # seconds
    status=$(printf '[%d/%d] %d%% · %d.%d MB/s · ETA %s' \
               "$done_n" "$total" $(( done_n * 100 / total )) \
               $(( speed10 / 10 )) $(( speed10 % 10 )) "$(fmt_time "$eta")")
    if (( tty )); then
      line="$status · $rel"
      printf '\r\033[K%s' "${line:0:cols-1}"
    elif (( done_n % 100 == 0 )); then
      echo "$status"
    fi
  done < <(printf '%s\0' "${TODO[@]}" | xargs -0 -n3 -P "$JOBS" bash -c 'work "$@"' _)

  (( tty )) && printf '\r\033[K'
  el=$(( ($(now_ms) - start) / 1000 ))
  echo "Wrote $((done_n - failed)) file(s), $(( bytes / 1000000 )) MB, in $(fmt_time "$el")."
fi

# Linux holds recent writes in memory, so the card may need a while to catch up.
echo "Flushing to card (this can take a few minutes)…"
sync_start=$(now_ms)
sync
echo "Flushed in $(fmt_time $(( ($(now_ms) - sync_start) / 1000 )))."

echo
echo "Done in $(fmt_time $(( ($(now_ms) - start) / 1000 ))). Removed $removed stale file(s)."
df -h "$DEST" | tail -n1 | awk '{print "Card: " $3 " used, " $4 " free"}'
if (( failed )); then
  echo "$failed file(s) failed — see the FAILED lines above. Run the script again to retry them." >&2
  exit 1
fi
