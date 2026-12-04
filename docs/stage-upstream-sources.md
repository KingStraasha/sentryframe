# Stage a new upstream input artifact (operator procedure)

This prepares the input to the publish workflow's **Download only the owner-pinned
upstream source collection** step, not a release asset. Use Python 3.12 and
owner-controlled private storage. Do not copy a previous release TAR or ZIP into
the artifact. The download directory itself must contain manifest.json plus its
listed original archives at their exact paths.

1. Obtain the reviewed manifest digest independently and select the corresponding
   trusted, quiescent original-archive cache. Never compute a replacement pin to
   make a failing cache pass. Use a private, nonsynchronized parent and a fresh
   destination outside the checkout and cache:
   ```sh
   python3.12 tools/stage_upstream_sources.py --root "$CACHE" \
     --manifest-sha256 "$PIN" --stage-to "$STAGE"
   python3.12 tools/stage_upstream_sources.py --root "$STAGE" --manifest-sha256 "$PIN"
   ```
   The staging helper only copies listed files, making independent regular files
   even when the local immutable inputs are hard-linked. It verifies all staged
   bytes (the cache manifest itself must not be hard-linked) with the release consumer's archive_paths/read_sources functions and
   refuses extra directories, files, links or specials and propagates listing errors in the finished directory.
2. Before claiming coverage, obtain digest-verified container-install-amd64 and
   container-install-arm64 artifacts for the exact integrated candidate commit.
   With CANDIDATE set to its full commit ID and CHECKOUT set to the verified
   candidate repository, generate a separate project archive; never mix it into
   STAGE. Independently validate the commit's provenance. Example (private new
   REVIEW directory; INVENTORIES is the verified extraction parent):
   ```sh
   set -eu
   git -C "$CHECKOUT" archive --format=tar "$CANDIDATE" > "$REVIEW/project.tar"
   project_pin=$(shasum -a 256 "$REVIEW/project.tar" | cut -d' ' -f1)
   python3.12 tools/source_inventory_check.py --sources "$STAGE" \
     --manifest-sha256 "$PIN" --revision "$CANDIDATE" \
     --project-archive "$REVIEW/project.tar" --project-archive-sha256 "$project_pin" \
     --inventory "$INVENTORIES/container-install-amd64" \
     --inventory "$INVENTORIES/container-install-arm64" > "$REVIEW/source-image-report.json"
   ```
   Require exit 0. If new package versions are missing, retain the old collection
   untouched, obtain exact upstream originals with independently verified origin
   and digests, review a separate revised manifest and pin, and start again.
   Lockfile matches are not a replacement for the four-image matrix.
3. Separately authorized repository operator: provide the staged directory on a
   trusted Actions runner, verify it there, then use the repository-pinned
   actions/upload-artifact action (as in publish-release.yml) with path set to
   the directory itself, a unique new artifact name, if-no-files-found: error,
   compression-level: 0, and a retention interval covering release. Do not expose
   a trusted runner to arbitrary pull requests. This is a required external
   operation, not performed by the staging tool. A workstation ZIP is not an
   Actions artifact and the standard release workflow consumes, not creates,
   this input.
4. Retain the same-repository run ID, exact artifact name, artifact ID, transport
   digest, and independent manifest pin. Read back by exact run and name with
   the release workflow's pinned download-artifact action and digest-mismatch:
   error. Run the verify-only command against its fresh download directory.
   Bind the new run/name and manifest pin in the owner's release evidence;
   qualify the final exact candidate revision if an evidence edit changes it.
   No step here grants rights, correspondence or release approval.
