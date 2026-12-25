"""Merge original blocks into bounded THnSparse objects in one ROOT file per tune."""

import argparse
from pathlib import Path
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipeline.query import collection, support
from pipeline.query.publication import publish_directory


def _digest(hist):
    return collection.cell_digest(collection._cells(hist))


def _native():
    return collection._native_merge()


def _empty_like(hist, name):
    return collection._empty_like(hist, name)


def _component_name(family, block, part):
    return "sparse_%s__block_%02d__part_%03d" % (family, block, part)


def _write_component(target, hist):
    # Fixed buffer preflight throws before ROOT can overflow; no giant clone.
    try:
        _native().SerializedSize(hist, collection.MAX_SPARSE_OBJECT_BYTES - 65536)
    except Exception as error:
        raise ValueError("sparse component serialization bound: " + str(error)) from error
    target.cd()
    if hist.Write(hist.GetName()) <= 0:
        raise ValueError("cannot write merged sparse object")
    size = target.GetKey(hist.GetName()).GetObjlen()
    if size > collection.MAX_SPARSE_OBJECT_BYTES:
        raise ValueError("merged sparse serialization exceeded bound")
    return size


def merge(index_path, expected_sha256, output):
    index = collection.read(index_path, expected_sha256)
    if index["layout"] != "SHARDED":
        raise ValueError("physical merge requires a sharded collection")
    output = Path(output).absolute()
    if output.exists():
        raise ValueError("merged collection destination already exists")
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="."+output.name+".stage-", dir=str(output.parent)))
    ROOT = collection._root()
    layout = collection.layout_for_index(index)
    partitions = []
    native = _native()
    publication_started = False
    try:
        for tune, ordinal in sorted(index["tune_ordinals"].items(), key=lambda x: x[1]):
            root_path = stage / ("tune-%02d.root" % ordinal)
            target = ROOT.TFile.Open(str(root_path), "CREATE")
            if not target or target.IsZombie():
                raise ValueError("cannot create merge ROOT")
            family_digests = {}
            objects = {}
            try:
                for family in collection.FAMILIES:
                    objects[family] = []
                    merged = None
                    baseline = None
                    entries = [0] * index["block_count"]
                    sources = [[] for _ in range(index["block_count"])]
                    serial = [0] * index["block_count"]

                    def flush(block):
                        i = block - 1
                        if not sources[i]:
                            return
                        hist = merged[i]
                        if hist.GetNbins() > entries[i]:
                            raise ValueError("sparse occupied cells exceed admitted fills")
                        hist.SetEntries(entries[i])
                        digest = _digest(hist)
                        print("MERGE_COMPONENT tune=%s family=%s block=%d part=%d cells=%d" %
                              (tune, family, block, serial[i], hist.GetNbins()), flush=True)
                        size = _write_component(target, hist)
                        objects[family].append({"name": hist.GetName(), "block": block,
                                                "part": serial[i],
                                                "source_ordinals": sources[i],
                                                "entries": entries[i],
                                                "cell_digest": digest,
                                                "serialized_bytes": size})
                        serial[i] += 1
                        entries[i] = 0
                        sources[i] = []
                        merged[i] = _empty_like(hist, _component_name(family, block, serial[i]))
                    print("MERGE_FAMILY tune=%s family=%s" % (tune, family), flush=True)
                    for shard in index["shards"]:
                        if not any(m["tune"] == tune for m in shard["members"]):
                            continue
                        source = ROOT.TFile.Open(shard["query_root"]["path"], "READ")
                        if not source or source.IsZombie():
                            raise ValueError("cannot open merge source")
                        try:
                            hist = collection.read_sparse(source, "sparse_"+family)
                            signature = collection._geometry(hist, layout["sparse"][family])
                            if baseline is not None and baseline != signature:
                                raise ValueError("merge geometry/dictionary differs")
                            baseline = signature
                            if merged is None:
                                merged = [_empty_like(hist, _component_name(family, block, 0))
                                          for block in range(1, index["block_count"] + 1)]
                            counts = collection.member_entry_counts(native, source, family, shard["members"],
                                                           ordinal, index["block_count"], layout)
                            if any(count > collection.MAX_COMPONENT_FILLS for count in counts):
                                raise ValueError("single source exceeds sparse component fill bound")
                            if any(old + count > collection.MAX_COMPONENT_FILLS
                                   for old, count in zip(entries, counts)):
                                for block in range(1, index["block_count"] + 1):
                                    flush(block)
                            native.Accumulate(hist, merged, ordinal)
                            for block, count in enumerate(counts, 1):
                                if any(m["tune_ordinal"] == ordinal and block in collection.member_blocks(m)
                                       for m in shard["members"]):
                                    entries[block-1] += int(count)
                                    sources[block-1].append(shard["ordinal"])
                            del hist
                        finally:
                            source.Close()
                    if merged is None:
                        raise ValueError("tune has no sparse contribution")
                    for block in range(1, index["block_count"] + 1):
                        flush(block)
                    objects[family].sort(key=lambda obj: (obj["block"], obj["part"]))
                    del merged
            finally:
                target.Close()
            source = ROOT.TFile.Open(str(root_path), "READ")
            if not source or source.IsZombie():
                raise ValueError("cannot reopen merged sparse ROOT")
            try:
                for family in collection.FAMILIES:
                    family_digests[family] = collection.cell_digest(collection.family_cells(
                        source, family, {"sparse_objects": objects}))
            finally:
                source.Close()
            part = {"tune": tune, "families": list(collection.FAMILIES),
                    "root": collection._fact(root_path), "cell_digests": family_digests,
                    "sparse_objects": objects}
            # Use the same component-aware verifier as cold collection readers.
            check = dict(index, shards=[], partitions=[part])
            collection._verify_sparse_roots(check, layout)
            partitions.append(part)
        merged_index = dict(index)
        merged_index["layout"] = "MERGED"
        merged_index["partitions"] = partitions
        # File locators change on publication; scientific identity does not.
        for part in partitions:
            part["root"]["path"] = str(output / Path(part["root"]["path"]).name)
        stored_index = collection.portable_index(merged_index, output / "index.json")
        support.atomic_json(stage / "index.json", stored_index, exclusive=True)
        independent = index["schema"] == collection.INDEPENDENT_SCHEMA
        parent_path = Path(index_path).absolute()
        if independent:
            parent_path = parent_path.relative_to(output.parent)
        receipt = {"schema": collection.INDEPENDENT_MERGE_SCHEMA if independent else collection.MERGE_SCHEMA,
                   "parent_index_path": str(parent_path),
                   "parent_index_sha256": expected_sha256,
                   "merged_index_sha256": support.sha_file(stage / "index.json"),
                   "scientific_identity_sha256": index["scientific_identity_sha256"],
                   "expected_sources_sha256": support.sha_bytes(
                       support.canonical(index["sources"]).encode("ascii")),
                   "partitions": stored_index["partitions"]}
        support.atomic_json(stage / "merge-receipt.json", receipt, exclusive=True)
        for path in stage.iterdir():
            support.fsync_file(path)
        support.fsync_directory(stage)
        publication_started = True
        publish_directory(stage, output)
        support.fsync_directory(output.parent)
        collection.verify_merge_lineage(output / "index.json", support.sha_file(output / "index.json"),
                               output / "merge-receipt.json",
                               support.sha_file(output / "merge-receipt.json"),
                               verification_output=output / "merge-verification.json")
        return output / "index.json"
    finally:
        if not publication_started and stage.exists():
            print("MERGE_RETAINED_STAGE=" + str(stage), file=sys.stderr, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("build")
    create.add_argument("--index", type=Path, required=True)
    create.add_argument("--expected-index-sha256", required=True)
    create.add_argument("--output", type=Path, required=True)
    verify = commands.add_parser("verify")
    verify.add_argument("--index", type=Path, required=True)
    verify.add_argument("--expected-index-sha256", required=True)
    verify.add_argument("--merge-receipt", type=Path, required=True)
    verify.add_argument("--merge-receipt-sha256", required=True)
    verify.add_argument("--verification-output", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "build":
            path = merge(args.index, args.expected_index_sha256, args.output)
            print("MERGED_COLLECTION_INDEX="+str(path))
            print("MERGED_COLLECTION_SHA256="+support.sha_file(path))
            print("MERGE_LINEAGE="+str(path.parent / "merge-receipt.json"))
            print("MERGE_LINEAGE_SHA256="+support.sha_file(path.parent / "merge-receipt.json"))
            print("MERGE_VERIFICATION="+str(path.parent / "merge-verification.json"))
            print("MERGE_VERIFICATION_SHA256="+
                  support.sha_file(path.parent / "merge-verification.json"))
        else:
            index = collection.read(args.index, args.expected_index_sha256,
                           verify_roots=False)
            if index["layout"] != "MERGED":
                raise ValueError("collection is not physically merged")
            collection.verify_merge_lineage(args.index, args.expected_index_sha256,
                                   args.merge_receipt,
                                   args.merge_receipt_sha256,
                                   verification_output=args.verification_output)
            print("MERGED_COLLECTION_VERIFIED="+index["scientific_identity_sha256"])
            if args.verification_output is not None:
                print("MERGE_VERIFICATION="+str(args.verification_output.absolute()))
                print("MERGE_VERIFICATION_SHA256="+
                      support.sha_file(args.verification_output.absolute()))
    except (OSError, ValueError, KeyError, TypeError) as error:
        print("ERROR: "+str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
