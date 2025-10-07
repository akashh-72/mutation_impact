import math
import pathlib
from typing import Dict, List, Optional, Tuple

import gemmi  # type: ignore


_BACKBONE_ATOMS = {"N", "CA", "C", "O"}
_STANDARD_RESIDUES = {
	"ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "HIS", "ILE",
	"LEU", "LYS", "MET", "PHE", "PRO", "SER", "THR", "TRP", "TYR", "VAL",
}

_ONE_TO_THREE = {
	"A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS", "Q": "GLN", "E": "GLU",
	"G": "GLY", "H": "HIS", "I": "ILE", "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE",
	"P": "PRO", "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL",
}

_THREE_TO_ONE = {v: k for k, v in _ONE_TO_THREE.items()}


def _extract_structure_polymer_sequence(struct: gemmi.Structure) -> List[Tuple[gemmi.Residue, str]]:
	seq: List[Tuple[gemmi.Residue, str]] = []
	for model in struct:
		for chain in model:
			for res in chain:
				if res.name in _STANDARD_RESIDUES:
					one = _THREE_TO_ONE.get(res.name, "X")
					seq.append((res, one))
	return seq


def _align_seq_to_structure(raw_sequence: str, struct: gemmi.Structure) -> Dict[int, gemmi.Residue]:
	"""Return mapping from 1-based sequence index to gemmi.Residue using a simple global alignment.

	If alignment fails, fall back to naive 1:1 mapping until min length.
	"""
	seq_pairs = _extract_structure_polymer_sequence(struct)
	struct_seq = "".join(one for _, one in seq_pairs)
	seq = raw_sequence
	# Simple Needleman-Wunsch with match=1, mismatch=-1, gap=-1
	n, m = len(seq), len(struct_seq)
	score = [[0]*(m+1) for _ in range(n+1)]
	ptr = [[0]*(m+1) for _ in range(n+1)]  # 1:diag, 2:up, 3:left
	for i in range(1, n+1):
		score[i][0] = -i
		ptr[i][0] = 2
	for j in range(1, m+1):
		score[0][j] = -j
		ptr[0][j] = 3
	for i in range(1, n+1):
		for j in range(1, m+1):
			match = score[i-1][j-1] + (1 if seq[i-1] == struct_seq[j-1] else -1)
			up = score[i-1][j] - 1
			left = score[i][j-1] - 1
			best = match
			p = 1
			if up > best:
				best = up
				p = 2
			if left > best:
				best = left
				p = 3
			score[i][j] = best
			ptr[i][j] = p
	# Traceback
	i, j = n, m
	mapping: Dict[int, gemmi.Residue] = {}
	while i > 0 and j > 0:
		p = ptr[i][j]
		if p == 1:
			# aligned
			if seq[i-1] == struct_seq[j-1]:
				res = seq_pairs[j-1][0]
				mapping[i] = res
			i -= 1
			j -= 1
		elif p == 2:
			i -= 1
		else:
			j -= 1
	# Fallback fill: naive mapping up to min length if empty
	if not mapping:
		k = min(n, len(seq_pairs))
		for idx in range(1, k+1):
			mapping[idx] = seq_pairs[idx-1][0]
	return mapping


def _vec(a: gemmi.Atom) -> gemmi.Vec3:
	return gemmi.Vec3(a.pos.x, a.pos.y, a.pos.z)


def _place_cb(n: gemmi.Atom, ca: gemmi.Atom, c: gemmi.Atom) -> gemmi.Vec3:
	r_ca = _vec(ca)
	r_n = _vec(n)
	r_c = _vec(c)
	n_dir = (r_n - r_ca).normalized()
	c_dir = (r_c - r_ca).normalized()
	bis = (n_dir + c_dir)
	if bis.length() == 0:
		bis = n_dir
	perp = n_dir.cross(c_dir)
	if perp.length() == 0:
		perp = gemmi.Vec3(1.0, 0.0, 0.0)
	cb_dir = (-0.6 * bis.normalized() + 0.8 * perp.normalized())
	if cb_dir.length() == 0:
		cb_dir = gemmi.Vec3(0.0, 0.0, 1.0)
	cb_dir = cb_dir.normalized()
	length = 1.53
	return r_ca + cb_dir * length


def _mutate_residue_keep_backbone(res: gemmi.Residue, to_three_letter: str) -> None:
	res.name = to_three_letter
	backbone_atoms: Dict[str, gemmi.Atom] = {}
	to_remove: List[gemmi.Atom] = []
	for at in res:
		name_stripped = at.name.strip()
		if name_stripped in _BACKBONE_ATOMS:
			backbone_atoms[name_stripped] = at
		else:
			to_remove.append(at)
	for at in to_remove:
		alt = at.altloc if at.altloc and at.altloc != "\x00" else ""
		try:
			res.remove_atom(at.name, alt, at.element)
		except Exception:
			pass
	if to_three_letter != "GLY" and "CA" in backbone_atoms and "N" in backbone_atoms and "C" in backbone_atoms:
		cb_pos = _place_cb(backbone_atoms["N"], backbone_atoms["CA"], backbone_atoms["C"])
		cb = gemmi.Atom()
		cb.name = " CB "
		cb.element = gemmi.Element("C")
		cb.occ = 1.0
		cb.b_iso = 20.0
		cb.pos = gemmi.Position(cb_pos.x, cb_pos.y, cb_pos.z)
		res.add_atom(cb)


def build_mutant_structure_stub(wt_structure_path: pathlib.Path, sequence: str, mutation: Dict[str, object], *, force_naive: bool = False) -> pathlib.Path:
	wt_path = pathlib.Path(wt_structure_path)
	if not wt_path.exists():
		raise FileNotFoundError(str(wt_path))
	from_res = str(mutation["from_res"]).upper()
	to_res = str(mutation["to_res"]).upper()
	pos = int(mutation["position"])  # 1-based
	to_three = _ONE_TO_THREE.get(to_res)
	if to_three is None:
		raise ValueError(f"Unsupported target residue: {to_res}")
	st = gemmi.read_structure(str(wt_path))
	pairs = _extract_structure_polymer_sequence(st)
	mapping = _align_seq_to_structure(sequence, st)
	res = mapping.get(pos)
	if res is None and force_naive and pairs:
		# naive 1:1 mapping fallback
		idx = pos - 1
		if 0 <= idx < len(pairs):
			res = pairs[idx][0]
	if res is None:
		raise ValueError(
			f"Could not map sequence position {pos} to a structure residue. Structure may have gaps; consider providing aligned structures or use force_naive."
		)
	_mutate_residue_keep_backbone(res, to_three)
	mut_code = f"{from_res}{pos}{to_res}"
	out_path = wt_path.with_name(wt_path.stem + f"_{mut_code}" + wt_path.suffix)
	io = st
	io.remove_empty_chains()
	if wt_path.suffix.lower() == ".cif" or wt_path.suffix.lower() == ".mmcif":
		gemmi.cif.write_minimal_pdbx(io, str(out_path))
	else:
		io.write_minimal_pdb(str(out_path))
	return out_path


def minimize_with_openmm(structure_path: pathlib.Path) -> pathlib.Path:
	"""Optionally minimize the structure using OpenMM if available.

	Requires packages: openmm, pdbfixer. Leaves the input unmodified and writes a *_min.pdb.
	"""
	try:
		from openmm import unit
		from openmm import LocalEnergyMinimizer
		from openmm.app import PDBFile, Modeller, ForceField, Simulation
		from openmm.openmm import LangevinIntegrator
		from pdbfixer import PDBFixer
	except Exception as exc:  # pragma: no cover
		raise ImportError("OpenMM and pdbfixer are required for minimization. Install: pip install openmm pdbfixer") from exc

	in_path = pathlib.Path(structure_path)
	out_path = in_path.with_name(in_path.stem + "_min" + in_path.suffix)
	# Fix missing atoms/hydrogens minimally
	fixer = PDBFixer(filename=str(in_path))
	fixer.findMissingResidues()
	fixer.findMissingAtoms()
	fixer.addMissingAtoms()
	fixer.addMissingHydrogens(pH=7.0)
	# Convert to OpenMM objects
	with open(out_path, "w", encoding="utf-8") as fh:
		PDBFile.writeFile(fixer.topology, fixer.positions, fh)
	pdb = PDBFile(str(out_path))
	mod = Modeller(pdb.topology, pdb.positions)
	ff = ForceField("amber14-all.xml", "amber14/tip3p.xml")
	system = ff.createSystem(mod.topology, nonbondedMethod=None, constraints=None)
	integrator = LangevinIntegrator(300*unit.kelvin, 1.0/unit.picosecond, 0.004*unit.picoseconds)
	sim = Simulation(mod.topology, system, integrator)
	sim.context.setPositions(mod.positions)
	LocalEnergyMinimizer.minimize(sim.context, tolerance=10.0*unit.kilojoule_per_mole, maxIterations=500)
	state = sim.context.getState(getPositions=True)
	with open(out_path, "w", encoding="utf-8") as fh:
		PDBFile.writeFile(mod.topology, state.getPositions(), fh)
	return out_path


def get_residue_for_sequence_position(wt_structure_path: pathlib.Path, sequence: str, position_1based: int, *, force_naive: bool = False) -> Tuple[str, str]:
	"""Return (chain_id, resid_label) for mapped residue at a given sequence position.

	resid_label is e.g. 'A 50' or includes insertion code if present.
	"""
	st = gemmi.read_structure(str(wt_structure_path))
	pairs = _extract_structure_polymer_sequence(st)
	mapping = _align_seq_to_structure(sequence, st)
	res = mapping.get(position_1based)
	if res is None and force_naive and pairs:
		idx = position_1based - 1
		if 0 <= idx < len(pairs):
			res = pairs[idx][0]
	if res is None:
		raise ValueError("Could not map sequence position to structure residue")
	chain = res.chain.name if hasattr(res, 'chain') and res.chain is not None else ""
	resid = f"{res.seqid}"
	return chain, resid
