import os
import pathlib
from typing import Optional
import requests

_PDB_DOWNLOAD_URL = "https://files.rcsb.org/download/{pdb_id}.pdb"
_ALPHAFOLD_URL = "https://alphafold.ebi.ac.uk/files/AF-{uniprot}-F1-model_v{version}.pdb"
_CACHE_DIR = pathlib.Path(os.getenv("MUT_IMPACT_CACHE", pathlib.Path.home() / ".mutation_impact"))


def _ensure_cache_dir() -> pathlib.Path:
	_CACHE_DIR.mkdir(parents=True, exist_ok=True)
	return _CACHE_DIR


def fetch_rcsb_pdb(pdb_id: str, *, cache: bool = True) -> pathlib.Path:
	pid = pdb_id.strip().upper()
	if len(pid) != 4:
		raise ValueError("PDB ID must be 4 characters")
	cache_dir = _ensure_cache_dir()
	out_path = cache_dir / f"{pid}.pdb"
	if cache and out_path.exists():
		return out_path
	url = _PDB_DOWNLOAD_URL.format(pdb_id=pid)
	r = requests.get(url, timeout=60)
	r.raise_for_status()
	out_path.write_bytes(r.content)
	return out_path


def fetch_alphafold_model(uniprot_id: str, *, version: Optional[int] = None, cache: bool = True) -> pathlib.Path:
	uid = uniprot_id.strip().upper()
	ver = version if version is not None else 4
	cache_dir = _ensure_cache_dir()
	out_path = cache_dir / f"AF-{uid}-v{ver}.pdb"
	if cache and out_path.exists():
		return out_path
	url = _ALPHAFOLD_URL.format(uniprot=uid, version=ver)
	r = requests.get(url, timeout=60)
	r.raise_for_status()
	out_path.write_bytes(r.content)
	return out_path
