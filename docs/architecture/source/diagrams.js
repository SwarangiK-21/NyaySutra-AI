// link("a","b",{from:"right",to:"left",label:"…",both:true}) draws an arrow between two elements by id.
const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
svg.setAttribute("class", "wires"); svg.setAttribute("width", document.body.offsetWidth); svg.setAttribute("height", document.body.offsetHeight);
svg.innerHTML = '<defs><marker id="m" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#0f3a5c"/></marker></defs>';
document.body.appendChild(svg);
function side(id, s, at = 0.5) {
  const r = document.getElementById(id).getBoundingClientRect();
  return { right: [r.right, r.top + r.height * at], left: [r.left, r.top + r.height * at], top: [r.left + r.width * at, r.top], bottom: [r.left + r.width * at, r.bottom] }[s];
}
function wire(pts, o = {}) {
  const e = document.createElementNS(NS, "polyline");
  e.setAttribute("points", pts.map((p) => p.join(",")).join(" ")); e.setAttribute("fill", "none"); e.setAttribute("stroke", "#0f3a5c"); e.setAttribute("stroke-width", 3.5);
  e.setAttribute("marker-end", "url(#m)"); if (o.both) e.setAttribute("marker-start", "url(#m)"); svg.appendChild(e);
}
function label(x, y, text, o = {}) {
  text.split("|").forEach((line, i) => { const e = document.createElementNS(NS, "text"); e.setAttribute("class", "lab"); e.setAttribute("x", x); e.setAttribute("y", y + i * 21);
    e.setAttribute("text-anchor", o.anchor || "middle"); e.textContent = line; svg.appendChild(e); });
}
function link(a, b, o = {}) {
  const f = o.from || "right", t = o.to || "left", p = side(a, f, o.at), q = side(b, t, o.at2 ?? o.at);
  if (f === "right" || f === "left") { if (Math.abs(p[1] - q[1]) < 40 && !o.bend) q[1] = p[1]; } else if (Math.abs(p[0] - q[0]) < 40) q[0] = p[0];
  const mid = (f === "right" || f === "left") ? (p[0] + q[0]) / 2 : (p[1] + q[1]) / 2;
  const pts = (p[0] === q[0] || p[1] === q[1]) ? [p, q] : (f === "right" || f === "left") ? [p, [mid, p[1]], [mid, q[1]], q] : [p, [p[0], mid], [q[0], mid], q];
  wire(pts, o);
  if (o.label) (f === "right" || f === "left") ? label((p[0] + q[0]) / 2, Math.min(p[1], q[1]) - 12 - 21 * (o.label.split("|").length - 1), o.label) : label(p[0] + 12, (p[1] + q[1]) / 2 + 6, o.label, { anchor: "start" });
}
