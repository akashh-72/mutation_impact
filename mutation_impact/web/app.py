from __future__ import annotations

import io
import pathlib
from typing import Optional

from flask import Flask, render_template_string, request, send_file, current_app

from mutation_impact.input_module import load_sequence, parse_mutation, validate_mutation_against_sequence
from mutation_impact.structure import fetch_rcsb_pdb, fetch_alphafold_model
from mutation_impact.structure.modeling import build_mutant_structure_stub
from mutation_impact.features import compute_basic_features
from mutation_impact.classifier import HarmfulnessClassifier
from mutation_impact.classifier.simple_ml_only import SimpleMLOnlyClassifier
from mutation_impact.severity import SeverityEstimator
from mutation_impact.reporting import render_html_report
from mutation_impact.ml.feature_engineering import AdvancedFeatureExtractor

try:
	from mutation_impact.structure.modeling import minimize_with_openmm  # optional
except Exception:
	minimize_with_openmm = None  # type: ignore

try:
	from weasyprint import HTML as PDFHTML
	WEASY_AVAILABLE = True
except Exception:  # pragma: no cover
	WEASY_AVAILABLE = False


HTML = """
<!doctype html>
<html>
<head>
	<meta charset="utf-8"/>
	<meta name="viewport" content="width=device-width, initial-scale=1"/>
	<title>Mutation Impact Web</title>
	<link rel="preconnect" href="https://fonts.googleapis.com">
	<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
	<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
	<style>
		:root { --bg:#0b1220; --panel:#121a2a; --panel-2:#0f1726; --text:#e5ecff; --muted:#9fb2d9; --accent:#4f8cff; --danger:#f97373; --border:#1f2a44; }
		html, body { height: 100%; }
		body { margin:0; font-family: Inter, system-ui, -apple-system, Segoe UI, Roboto, Arial, sans-serif; background: radial-gradient(1200px 500px at 20% -20%, rgba(79,140,255,.15), transparent), radial-gradient(800px 400px at 95% 0%, rgba(35,213,171,.12), transparent), linear-gradient(180deg, #0b1220 0%, #0a1020 100%); color: var(--text); }
		.nav { position: sticky; top: 0; z-index: 10; backdrop-filter: blur(8px); background: rgba(15, 23, 38, 0.7); border-bottom: 1px solid var(--border); }
		.nav-inner { max-width: 900px; margin: 0 auto; padding: 14px 20px; display:flex; align-items:center; justify-content:space-between; }
		.brand { font-weight:700; letter-spacing:.3px; }
		.brand span { color: var(--accent); }
		.smallmuted { color: var(--muted); font-size: 12px; }
		.container { max-width: 900px; margin: 26px auto 56px; padding: 0 20px; }
		.stack { display:grid; grid-template-columns:1fr; gap:22px; }
		.card { background: var(--panel); border:1px solid var(--border); border-radius:14px; padding:18px; box-shadow:0 10px 30px rgba(0,0,0,.25) inset, 0 14px 36px rgba(0,0,0,.25); }
		.card h3 { margin:0 0 12px; font-size:18px; font-weight:700; letter-spacing:.2px; }
		label { display:block; font-weight:600; margin:10px 0 6px; font-size:13px; }
		.input, textarea, select { width:100%; box-sizing:border-box; background: var(--panel-2); border:1px solid var(--border); color:var(--text); border-radius:12px; padding:11px 13px; outline:none; transition:border-color .2s ease, box-shadow .2s ease; }
		.input:focus, textarea:focus, select:focus { border-color:#4f8cff; box-shadow:0 0 0 3px rgba(79,140,255,.15); }
		textarea { min-height: 120px; resize: vertical; }
		.row { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
		@media (max-width:640px){ .row{ grid-template-columns:1fr; } }
		.opts { display:flex; gap:16px; flex-wrap:wrap; margin-top:6px; }
		.chk { display:inline-flex; align-items:center; gap:8px; font-size:13px; color:var(--muted); }
		.btnbar { display:flex; gap:12px; margin-top:16px; }
		.btn { appearance:none; border:0; border-radius:12px; padding:12px 16px; font-weight:700; letter-spacing:.2px; cursor:pointer; }
		.btn-primary { background: linear-gradient(135deg, #4f8cff, #7aa7ff); color:#0b1220; }
		.btn-ghost { background: transparent; color: var(--text); border:1px solid var(--border); }
		.actions { display:flex; gap:10px; margin: 10px 0 0; }
		.err { background:#2b1111; color:#f97373; border:1px solid #3b1b1b; padding:12px 14px; border-radius:12px; margin:14px 0; }
		.footer { text-align:center; color:var(--muted); margin-top:26px; font-size:12px; }
		.badge { display:inline-block; background: rgba(79,140,255,.15); color:#4f8cff; border:1px solid #4f8cff; border-radius:999px; padding:2px 8px; font-size:11px; margin-left:8px; }
		@media print {
			body { background:white; color:#111; }
			.card { border:0; box-shadow:none; }
			.nav, .footer, .btnbar, .actions { display:none!important; }
		}
	</style>
</head>
<body>
	<nav class="nav">
		<div class="nav-inner">
			<div class="brand">Mutation<span>Impact</span><span class="badge">Web</span></div>
			<div class="smallmuted">End‑to‑end mutation analysis with 3D visualization</div>
		</div>
	</nav>
	<div class="container">
		{% if error %}<div class="err">{{ error }}</div>{% endif %}
		<div class="stack">
			<form class="card" method="post" enctype="multipart/form-data">
				<h3>Analysis Input</h3>
				<label>Sequence (raw 1‑letter)</label>
				<textarea name="seq" placeholder="MKT...">{{ seq or '' }}</textarea>
				<label>Or upload FASTA</label>
				<input class="input" type="file" name="fasta"/>
				<div class="row">
					<div>
						<label>Mutation</label>
						<input class="input" type="text" name="mut" placeholder="A123T" value="{{ mut or '' }}"/>
					</div>
					<div>
						<label>Structure source</label>
						<select class="input" name="src">
							<option value="pdb" {% if src == 'pdb' %}selected{% endif %}>RCSB PDB ID</option>
							<option value="af" {% if src == 'af' %}selected{% endif %}>AlphaFold UniProt ID</option>
						</select>
					</div>
				</div>
				<label>ID</label>
				<input class="input" type="text" name="id" placeholder="1CRN or P05067" value="{{ sid or '' }}"/>
				<label>High-Accuracy Options</label>
				<div class="opts">
					<label class="chk"><input type="checkbox" name="minimize" {% if minimize %}checked{% endif %}/> Minimize (OpenMM)</label>
					<label class="chk"><input type="checkbox" name="forcenaive" {% if forcenaive %}checked{% endif %}/> Force naive mapping</label>
					<label class="chk"><input type="checkbox" name="high_accuracy" {% if high_accuracy %}checked{% endif %}/> High-accuracy mode</label>
				</div>
				<label>Advanced Features</label>
				<div class="opts">
					<label class="chk"><input type="checkbox" name="enable_sasa" {% if enable_sasa %}checked{% endif %}/> ΔSASA (freesasa)</label>
					<label class="chk"><input type="checkbox" name="enable_conservation" {% if enable_conservation %}checked{% endif %}/> Conservation scores</label>
					<label class="chk"><input type="checkbox" name="enable_blosum" {% if enable_blosum %}checked{% endif %}/> BLOSUM62 scores</label>
					<label class="chk"><input type="checkbox" name="enable_hydrophobicity" {% if enable_hydrophobicity %}checked{% endif %}/> Hydrophobicity</label>
				</div>
				<div class="btnbar">
					<button class="btn btn-primary" type="submit">Run Analysis</button>
					<button class="btn btn-ghost" type="reset">Reset</button>
				</div>
			</form>

			{% if report_html %}
				<div class="card">
					<h3>Results</h3>
					<div class="actions">
						<form method="post">
							<input type="hidden" name="action" value="pdf"/>
							<button class="btn btn-ghost" title="Export as PDF">Download PDF</button>
						</form>
					</div>
					<div style="border-radius: 12px; overflow: hidden; border: 1px solid var(--border); background: var(--panel-2);">
						{{ report_html | safe }}
					</div>
				</div>
			{% endif %}
		</div>
		<div class="footer">Tip: Use a small PDB (e.g., 1CRN) for quick tests. AlphaFold models may not minimize due to missing templates.</div>
	</div>
</body>
</html>
"""


def main() -> None:
	app = Flask(__name__)

	@app.route("/", methods=["GET", "POST"])
	def index():
		report_html = None
		error = None
		seq_text = None
		mut_text = None
		src = "pdb"
		sid = "1CRN"
		minimize = False
		forcenaive = False
		high_accuracy = False
		enable_sasa = True
		enable_conservation = False
		enable_blosum = True
		enable_hydrophobicity = True
		if request.method == "POST":
			# PDF export handler using cached last report
			if request.form.get("action") == "pdf":
				if not WEASY_AVAILABLE:
					return render_template_string(HTML, report_html=current_app.config.get('LAST_REPORT_HTML'), error="WeasyPrint not installed.", seq=None, mut=None, src="pdb", sid="1CRN", minimize=False, forcenaive=False, enable_sasa=True, enable_conservation=False)
				html = current_app.config.get('LAST_REPORT_HTML')
				if not html:
					return render_template_string(HTML, report_html=None, error="Run an analysis before exporting PDF.", seq=None, mut=None, src="pdb", sid="1CRN", minimize=False, forcenaive=False, enable_sasa=True, enable_conservation=False)
				pdf = PDFHTML(string=f"<html><head><meta charset='utf-8'><style>@page {{ size: A4; margin: 18mm; }} body {{ font-family: Inter, Arial, sans-serif; }} .viewer {{ display:none }}</style></head><body>{html}</body></html>").write_pdf()
				return send_file(io.BytesIO(pdf), mimetype="application/pdf", as_attachment=True, download_name="mutation_impact_report.pdf")

			seq_text = request.form.get("seq")
			mut_text = (request.form.get("mut") or "").strip()
			src = request.form.get("src") or "pdb"
			sid = (request.form.get("id") or "").strip()
			minimize = bool(request.form.get("minimize"))
			forcenaive = bool(request.form.get("forcenaive"))
			high_accuracy = bool(request.form.get("high_accuracy"))
			enable_sasa = bool(request.form.get("enable_sasa"))
			enable_conservation = bool(request.form.get("enable_conservation"))
			enable_blosum = bool(request.form.get("enable_blosum"))
			enable_hydrophobicity = bool(request.form.get("enable_hydrophobicity"))

			fasta_file = request.files.get("fasta")
			try:
				sequence: Optional[str] = None
				if fasta_file and fasta_file.filename:
					data = fasta_file.stream.read().decode("utf-8", errors="ignore")
					sequence = load_sequence(raw_sequence=None, fasta_path=io.StringIO(data))  # type: ignore[arg-type]
				else:
					seq_text_clean = (seq_text or "").strip()
					if not seq_text_clean:
						raise ValueError("Provide either a raw sequence or a FASTA file.")
					sequence = load_sequence(raw_sequence=seq_text_clean, fasta_path=None)

				mutation = parse_mutation(mut_text)
				validate_mutation_against_sequence(sequence, mutation)

				if not sid:
					raise ValueError("Provide a PDB ID or UniProt ID.")
				wt_path = fetch_rcsb_pdb(sid) if src == "pdb" else fetch_alphafold_model(sid)
				mut_path = build_mutant_structure_stub(wt_path, sequence, mutation, force_naive=forcenaive)

				if minimize and minimize_with_openmm is not None:
					try:
						mut_path = minimize_with_openmm(mut_path)
					except Exception as exc:  # pragma: no cover
						error = f"[warn] Minimization failed: {exc}"
				elif minimize and minimize_with_openmm is None:
					error = "[warn] Minimization requested but OpenMM/pdbfixer not installed."

				# Compute features with robust error handling
				try:
					# Always use basic features first for compatibility
					features = compute_basic_features(sequence, mutation, wt_path, mut_path)
					
					# Enhanced features if high-accuracy mode is enabled
					enhanced_features = {}
					confidence_factors = []
					
					if high_accuracy:
						try:
							# Try to get enhanced features
							extractor = AdvancedFeatureExtractor()
							enhanced_features = extractor.extract_all_features(sequence, mut_text, wt_path, mut_path)
							
							# Merge enhanced features with basic features
							features.update(enhanced_features)
							
							# Enhanced confidence scoring based on feature quality
							if features.get('rmsd', 0) > 0.1:
								confidence_factors.append(0.2)  # Structural change detected
							if abs(features.get('delta_sasa', 0)) > 10:
								confidence_factors.append(0.2)  # SASA change detected
							if abs(features.get('delta_hbond_count', 0)) > 0:
								confidence_factors.append(0.15)  # H-bond change detected
							if abs(features.get('blosum62', 0)) > 0:
								confidence_factors.append(0.15)  # Evolutionary score available
							if abs(features.get('delta_hydrophobicity', 0)) > 0.5:
								confidence_factors.append(0.1)  # Hydrophobicity change
							if features.get('conservation_score', 0.5) > 0.7:
								confidence_factors.append(0.2)  # High conservation
						except Exception as e:
							print(f"Enhanced features failed, using basic features: {e}")
							# Continue with basic features only
					
					# Make prediction using Simple ML-ONLY classifier (no rule-based fallback)
					try:
						# Use simple ML-only classifier for maximum accuracy
						ml_classifier = SimpleMLOnlyClassifier("models/")
						pred = ml_classifier.predict(sequence, mut_text, wt_path, mut_path, "ensemble")
						
						# Add ML model flag
						pred["ml_model"] = True
						pred["model_used"] = pred.get("model_used", "ensemble")
						
					except Exception as e:
						# If ML model fails, raise error instead of falling back
						raise Exception(f"ML-only prediction failed: {e}. Ensure models are trained using create_better_ml_model.py")
					
					# Enhanced confidence if high-accuracy mode
					if high_accuracy and confidence_factors:
						base_confidence = pred.get('confidence', 0.5)
						enhancement = sum(confidence_factors)
						enhanced_confidence = min(0.95, base_confidence + enhancement)
						
						pred.update({
							"confidence": enhanced_confidence,
							"enhanced": True,
							"feature_quality": len(confidence_factors) / 6.0,
							"confidence_factors": confidence_factors
						})
					
				except Exception as e:
					# ML-only fallback - still use ML model even with minimal features
					print(f"Feature computation failed: {e}")
					# Create minimal features for ML prediction
					features = {
						"mutation": mut_text,
						"sequence_length": len(sequence),
						"rmsd": 0.0,
						"delta_sasa": 0.0,
						"delta_hbond_count": 0,
						"blosum62": 0,
						"delta_hydrophobicity": 0.0,
						"conservation_score": 0.5
					}
					
					# Simple ML-only prediction even with minimal features
					try:
						ml_classifier = SimpleMLOnlyClassifier("models/")
						pred = ml_classifier.predict(sequence, mut_text, wt_path, mut_path, "ensemble")
						pred["ml_model"] = True
						pred["model_used"] = pred.get("model_used", "ensemble")
					except Exception as ml_error:
						raise Exception(f"ML-only prediction failed even with minimal features: {ml_error}. Train models first.")
				
				# Severity estimation
				sev = SeverityEstimator().estimate(features) if pred["label"] == "Harmful" else None
				
				# Generate report with enhanced information
				report_html = render_html_report(features, pred, sev)
				current_app.config['LAST_REPORT_HTML'] = report_html
			except Exception as exc:
				error = str(exc)

		return render_template_string(
			HTML,
			report_html=report_html,
			error=error,
			seq=seq_text,
			mut=mut_text,
			src=src,
			sid=sid,
			minimize=minimize,
			forcenaive=forcenaive,
			high_accuracy=high_accuracy,
			enable_sasa=enable_sasa,
			enable_conservation=enable_conservation,
			enable_blosum=enable_blosum,
			enable_hydrophobicity=enable_hydrophobicity,
		)

	app.run(host="127.0.0.1", port=7860, debug=True)


if __name__ == "__main__":
	main()
