import re
from typing import Dict, Optional

try:
	from Bio import SeqIO  # type: ignore
except Exception:  # pragma: no cover
	SeqIO = None  # type: ignore

# Valid IUPAC amino acids (1-letter). Include "X" for unknown.
_VALID_AA = set("ACDEFGHIKLMNPQRSTVWYXOUBZJ")


def _normalize_sequence(raw: str) -> str:
	seq = raw.strip().upper().replace("\n", "").replace("\r", "")
	return seq


def load_sequence(*, raw_sequence: Optional[str] = None, fasta_path: Optional[str] = None) -> str:
	"""Load a protein sequence from raw string or single-entry FASTA file.

	Exactly one of raw_sequence or fasta_path must be provided.
	"""
	if (raw_sequence is None) == (fasta_path is None):
		raise ValueError("Provide exactly one of raw_sequence or fasta_path")
	if raw_sequence is not None:
		sequence = _normalize_sequence(raw_sequence)
	else:
		if SeqIO is None:
			raise ImportError("biopython is required to read FASTA files")
		records = list(SeqIO.parse(fasta_path, "fasta"))  # type: ignore[arg-type]
		if len(records) == 0:
			raise ValueError("No sequences found in FASTA file")
		if len(records) > 1:
			raise ValueError("FASTA contains multiple sequences; provide a single sequence")
		sequence = _normalize_sequence(str(records[0].seq))

	if not sequence:
		raise ValueError("Sequence is empty after normalization")
	invalid = [c for c in sequence if c not in _VALID_AA]
	if invalid:
		raise ValueError(f"Sequence contains invalid residue codes: {sorted(set(invalid))}")
	return sequence


_MUT_RE = re.compile(r"^(?P<from>[A-Za-z])(?P<pos>\d+)(?P<to>[A-Za-z])$")


def parse_mutation(mutation_str: str) -> Dict[str, object]:
	"""Parse a point mutation like A123T.

	Returns a dict with from_res, position (int), to_res.
	"""
	m = _MUT_RE.match(mutation_str.strip())
	if not m:
		raise ValueError("Mutation must be in format A123T")
	from_res = m.group("from").upper()
	to_res = m.group("to").upper()
	position = int(m.group("pos"))
	if from_res not in _VALID_AA or to_res not in _VALID_AA:
		raise ValueError("Invalid amino acid code in mutation")
	return {"from_res": from_res, "position": position, "to_res": to_res}


def validate_mutation_against_sequence(sequence: str, mutation: Dict[str, object]) -> None:
	"""Validate that mutation fits the sequence: position bounds and from_res match.
	Raises ValueError on mismatch.
	"""
	pos = int(mutation["position"])  # type: ignore[index]
	if pos < 1 or pos > len(sequence):
		raise ValueError(f"Mutation position {pos} out of bounds for sequence length {len(sequence)}")
	seq_res = sequence[pos - 1]
	if seq_res != mutation["from_res"]:  # type: ignore[index]
		raise ValueError(
			f"Sequence residue {seq_res} at position {pos} does not match mutation from-res {mutation['from_res']}"
		)
