# Receive the Devin branch's Intel Sonoma transfer

The historical `qualify-native-kit-14.8.2.sh` launcher tests **a different main commit and a 32-patch transfer**. Do not use it for the Devin branch. A Linux export or host-only toolchain test is not release qualification.

1. Get a successful **Devin Intel Sonoma compiler transfer** run on `fassivemruzzfan/native-kit`, branch `devin/1798141856-intel-sonoma`. Record its full head SHA, run ID, and the artifact ID for **`sonoma-devin-linux-ir-<full-head-sha>`**, *not* the separate receipt ZIP. Run this receiver from a checkout containing the script. It fetches an independent snapshot of the official public Devin branch; your local remote and working tree do not select the code to test.
2. Download the **original ZIP**. A signed-in GitHub download or `gh api repos/fassivemruzzfan/native-kit/actions/artifacts/"$ARTIFACT"/zip > devin-ir.zip` preserves its bytes. Don't unpack/repack the ZIP or substitute the earlier main archive. Keep the download outside your checkout.
3. On the connected native Intel Mac running **macOS 14.8.2 (23J126)**, with the [documented tools and logged-in GUI](SONOMA-14.8.2.md), run:

   ```sh
   python3 -B compiler/receive_devin_transfer.py \
     --source "$FULL_SHA" --run "$RUN_ID" --artifact "$ARTIFACT" \
     /absolute/path/to/devin-ir.zip /absolute/new-work-dir
   ```

The receiver checks publicly reported GitHub repository, branch, workflow, successful job, run, immutable artifact ID, SHA-256 and byte count; independently applies the producer commit's patch queue to the pinned upstream Blood commit; checks inner tar structure, target, individual shard inventory and the compiler source receipt against that real patched Git tree. It uses an unauthenticated metadata read; downloading the Actions archive can separately require GitHub sign-in. It does not install dependencies or post results anywhere. Work must be new and outside the checkout. It keeps all transfer evidence and, on the exact host, invokes the full qualification at the validated commit. Only `WORK/result/qualification.json` from successful completion is a full native result.

By default, both the exporter and the qualification use `$FULL_SHA`. To test a later SDK, manifest or qualification-only change on Devin, add `--qualify-commit "$GATE_SHA"`. The receiver requires the producer to be an ancestor of that full gate SHA, the gate to be on the verified Devin branch, and all IR-producing inputs to be unchanged (patches, bootstrap, source receipt, host projection, archive verification and producer workflow). It uses a separate clean checkout for the later gate. The SDK is rebuilt there; the earlier SHA remains the IR producer. `WORK/receipts/QUALIFICATION-INPUT.json` retains both identities and the validated input digest; it is not a pass receipt.

For the historical 38-patch export at `19b03a34d480bfd78d245d14f05a76490e5277c0`, pass `--qualify-commit 2123c175fdfef64397f7f7fd4d124ca7fef1c9e9`. This gate includes the WebKit initialization fix required for Sonoma profile cleanup. The receiver rejects earlier native gate revisions before unpacking the archive.

For a **nonexecuting transfer check** on Linux or macOS, add `--verify-only`. This saves the input tar and provenance in `WORK/transfer/` and `WORK/receipts/`; it must not write a qualification file. To continue after that check on the same Mac, run the `compiler/qualify_sonoma_1482.py` under the `gate_checkout` named by `WORK/receipts/QUALIFICATION-INPUT.json`, with `WORK/transfer/blood-x86_64-ir.tar.gz` and a new absolute result directory as its two arguments. Preserve `WORK/receipts`. A failed native stage retains its diagnostics but does not qualify the port.
