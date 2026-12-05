#!/bin/bash
# Object storage for the cloud runs, one interface for AWS S3, Google Cloud Storage and Oracle Object Storage
# (carhybrid/cloud/README.md). Source it:  . carhybrid/cloud/store.sh
#
#   store_cp  <src> <dst>        a local path, "-" (stdin / stdout) or a URI on either side
#   store_ls  <uri prefix/>      the object names directly under the prefix, one per line (no folders)
#   store_rm  <uri>              delete one object (exit != 0 if it was not there)
#   store_exists <uri>           exit 0 if the object exists
#   store_sync_results <dir> <uri prefix>   upload a case folder's results (json, log, out, md, png, npz)
#
# URIs: s3://bucket/key (aws; the binary in $AWS, default aws), gs://bucket/key (gcloud storage),
# oci://bucket/key (oci os object; namespace $OCI_NS or the tenancy's own; auth $OCI_CLI_AUTH, e.g.
# instance_principal on an OCI instance).
STORE_AWS=${AWS:-aws}

_scheme() { echo "${1%%://*}"; }
_bucket() { local r=${1#*://}; echo "${r%%/*}"; }
_key() { local r=${1#*://}; [[ "$r" == */* ]] && echo "${r#*/}" || echo ""; }
_oci() { oci os object "$@" ${OCI_NS:+--namespace "$OCI_NS"} ${OCI_CLI_AUTH:+--auth "$OCI_CLI_AUTH"}; }

_fpath() { echo "/${1#file://}" | sed 's#^//*#/#'; }

store_cp() {
  local src=$1 dst=$2
  if [[ "$src" == file://* ]]; then
    local f; f=$(_fpath "$src"); [ -f "$f" ] || return 1
    if [ "$dst" = - ]; then cat "$f"; else cp "$f" "$dst"; fi; return
  fi
  if [[ "$dst" == file://* ]]; then
    local f; f=$(_fpath "$dst"); mkdir -p "$(dirname "$f")"
    if [ "$src" = - ]; then cat > "$f"; else cp "$src" "$f"; fi; return
  fi
  if [[ "$src" == *://* ]]; then
    case $(_scheme "$src") in
      s3) $STORE_AWS s3 cp --only-show-errors "$src" "$dst" ;;
      gs) if [ "$dst" = - ]; then gcloud storage cat "$src"; else gcloud storage cp --quiet "$src" "$dst"; fi ;;
      oci) if [ "$dst" = - ]; then _oci get --bucket-name "$(_bucket "$src")" --name "$(_key "$src")" --file - 2>/dev/null
           else local f=$dst; [ -d "$dst" ] && f="$dst/$(basename "$(_key "$src")")"
                _oci get --bucket-name "$(_bucket "$src")" --name "$(_key "$src")" --file "$f" > /dev/null 2>&1; fi ;;
    esac
  else
    case $(_scheme "$dst") in
      s3) $STORE_AWS s3 cp --only-show-errors "$src" "$dst" ;;
      gs) if [ "$src" = - ]; then gcloud storage cp --quiet - "$dst"; else gcloud storage cp --quiet "$src" "$dst"; fi ;;
      oci) local f=$src; if [ "$src" = - ]; then f=$(mktemp); cat > "$f"; fi
           _oci put --bucket-name "$(_bucket "$dst")" --name "$(_key "$dst")" --file "$f" --force > /dev/null; local rc=$?
           [ "$src" = - ] && rm -f "$f"; return $rc ;;
    esac
  fi
}

store_ls() {
  local u=$1 k
  k=$(_key "$u")
  case $(_scheme "$u") in
    file) local d; d=$(_fpath "$u"); [ -d "$d" ] && find "$d" -maxdepth 1 -type f -printf '%f\n' ;;
    s3) $STORE_AWS s3 ls "$u" 2>/dev/null | awk '$1 != "PRE" {print $4}' ;;
    gs) gcloud storage ls "$u" 2>/dev/null | grep -v '/$' | sed "s#^gs://$(_bucket "$u")/${k}##" ;;
    oci) _oci list --bucket-name "$(_bucket "$u")" --prefix "$k" --all --query 'data[].name' --raw-output 2>/dev/null \
           | tr -d '[]", ' | grep -v '^$' | sed "s#^${k}##" | grep -v '/' ;;
  esac
}

store_rm() {
  case $(_scheme "$1") in
    file) rm "$(_fpath "$1")" 2>/dev/null ;;
    s3) $STORE_AWS s3 rm --only-show-errors "$1" ;;
    gs) gcloud storage rm --quiet "$1" ;;
    oci) _oci delete --bucket-name "$(_bucket "$1")" --name "$(_key "$1")" --force > /dev/null ;;
  esac
}

store_exists() {
  case $(_scheme "$1") in
    file) [ -e "$(_fpath "$1")" ] ;;
    s3) $STORE_AWS s3 ls "$1" > /dev/null 2>&1 ;;
    gs) gcloud storage ls "$1" > /dev/null 2>&1 ;;
    oci) _oci head --bucket-name "$(_bucket "$1")" --name "$(_key "$1")" > /dev/null 2>&1 ;;
  esac
}

store_sync_results() {
  local dir=$1 dst=$2 f
  case $(_scheme "$dst") in
    s3) $STORE_AWS s3 sync --only-show-errors "$dir" "$dst" --exclude "*" --include "*.json" --include "*.log" \
          --include "*.out" --include "*.md" --include "*.png" --include "*.npz" ;;
    file) (cd "$dir" && find . -type f \( -name "*.json" -o -name "*.log" -o -name "*.out" -o -name "*.md" -o -name "*.png" \
             -o -name "*.npz" \) -print0) | while IFS= read -r -d '' f; do store_cp "$dir/${f#./}" "$dst/${f#./}"; done; true ;;
    gs) local fl=(); for f in "$dir"/*.json "$dir"/*.log "$dir"/*.out "$dir"/*.md "$dir"/*.png "$dir"/*.npz; do
          [ -f "$f" ] && fl+=("$f"); done         # one gcloud call for all (each call costs ~1-2 s to start; GCP's
        [ ${#fl[@]} = 0 ] || gcloud storage cp --quiet "${fl[@]}" "${dst%/}/"; true ;;   # preemption notice is ~30 s)
    *) for f in "$dir"/*.json "$dir"/*.log "$dir"/*.out "$dir"/*.md "$dir"/*.png "$dir"/*.npz; do
         [ -f "$f" ] && store_cp "$f" "$dst/$(basename "$f")"
       done; true ;;
  esac
}
