"""ledgerline CLI: seed, episode, mcp, score."""

import argparse
import json
import sys
from pathlib import Path

from ledgerline.harness.agents import AGENTS
from ledgerline.harness.episode import Episode
from ledgerline.harness.hashing import db_hash
from ledgerline.seed.generator import generate
from ledgerline.seed.paths import EpisodePaths
from ledgerline.tasks import TASKS


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ledgerline")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("seed", help="generate an Episode DB for a task's scenarios")
    sp.add_argument("--seed", type=int, required=True)
    sp.add_argument("--out", type=Path, required=True, help="path of the .db to write")
    sp.add_argument("--task", choices=sorted(TASKS), default="pay_one_invoice")

    ep = sub.add_parser("episode", help="create an Episode, run an agent, print the Result")
    ep.add_argument("--task", choices=sorted(TASKS), required=True)
    ep.add_argument("--seed", type=int, required=True)
    ep.add_argument("--agent", choices=sorted(AGENTS), required=True)
    ep.add_argument("--runs", type=Path, default=Path("runs"))

    bp = sub.add_parser("batch", help="run many Episodes in parallel; print a reward summary")
    bp.add_argument("--task", choices=sorted(TASKS), required=True)
    bp.add_argument("--seeds", required=True, help="range like 1-100")
    bp.add_argument("--agent", choices=sorted(AGENTS), required=True)
    bp.add_argument("--workers", type=int, default=None)
    bp.add_argument("--runs", type=Path, default=Path("runs"))

    mp = sub.add_parser("mcp", help="serve the Clerk MCP tools over stdio for a live agent")
    mp.add_argument("--db", type=Path, required=True)

    sc = sub.add_parser("score", help="score an existing Episode DB (e.g. after a live agent)")
    sc.add_argument("--task", choices=sorted(TASKS), required=True)
    sc.add_argument("--db", type=Path, required=True)

    args = p.parse_args(argv)
    if args.cmd == "seed":
        paths = EpisodePaths(args.out)
        m = generate(args.seed, list(TASKS[args.task].scenarios), paths)
        print(
            f"wrote {paths.db} (business date {m.business_date}); manifest is hidden at "
            f"{paths.manifest}"
        )
    elif args.cmd == "episode":
        episode = Episode.create(args.task, args.seed, args.runs)
        AGENTS[args.agent](episode)
        _print_result(episode)
    elif args.cmd == "batch":
        from ledgerline.harness.parallel import run_many

        lo, hi = (int(x) for x in args.seeds.split("-"))
        outcomes = run_many(args.task, list(range(lo, hi + 1)), args.agent, args.runs, args.workers)
        rewards = [o.result.reward for o in outcomes]
        print(
            json.dumps(
                {
                    "episodes": len(rewards),
                    "reward_1": sum(rewards),
                    "failed_seeds": [o.seed for o in outcomes if o.result.reward == 0],
                }
            )
        )
    elif args.cmd == "mcp":
        from ledgerline.mcp.server import build_server

        if not args.db.is_file():
            print(f"no such Episode DB: {args.db}", file=sys.stderr)
            return 2
        build_server(args.db, EpisodePaths(args.db).artifacts).run("stdio")
    elif args.cmd == "score":
        _print_result(Episode.open(args.task, args.db))
    return 0


def _print_result(episode: Episode) -> None:
    result = episode.score()
    out = result.model_dump(mode="json")
    out["db_hash"] = db_hash(episode.db_path, episode.artifacts_dir)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    raise SystemExit(main())
