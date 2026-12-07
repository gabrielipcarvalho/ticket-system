// Constellation particles (§4.1) — lightweight canvas animation
export function initConstellation(canvasId = 'constellation') {
  const canvas = document.getElementById(canvasId);
  if (!canvas) return;

  // Respect reduced motion preference
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  const ctx = canvas.getContext('2d');
  const particles = [];
  const count = 110;
  const maxDist = 150;
  const speed = 0.4;
  let frameId;

  function resize() {
    canvas.width = canvas.offsetWidth * window.devicePixelRatio;
    canvas.height = canvas.offsetHeight * window.devicePixelRatio;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.scale(window.devicePixelRatio, window.devicePixelRatio);
  }

  function init() {
    resize();
    window.addEventListener('resize', resize);
    for (let i = 0; i < count; i++) {
      particles.push({
        x: Math.random() * canvas.offsetWidth,
        y: Math.random() * canvas.offsetHeight,
        vx: (Math.random() - 0.5) * speed,
        vy: (Math.random() - 0.5) * speed,
        r: Math.random() < 0.15 ? Math.random() * 1.5 + 1.5 : Math.random() * 1.2 + 0.4,
        brightness: Math.random() * 0.4 + 0.45,
      });
    }
  }

  function animate() {
    const w = canvas.offsetWidth;
    const h = canvas.offsetHeight;
    ctx.clearRect(0, 0, w, h);

    for (const p of particles) {
      p.x += p.vx;
      p.y += p.vy;
      if (p.x < 0 || p.x > w) p.vx *= -1;
      if (p.y < 0 || p.y > h) p.vy *= -1;
    }

    for (let i = 0; i < particles.length; i++) {
      for (let j = i + 1; j < particles.length; j++) {
        const dx = particles[i].x - particles[j].x;
        const dy = particles[i].y - particles[j].y;
        const dist = Math.sqrt(dx * dx + dy * dy);
        if (dist < maxDist) {
          const opacity = 1 - dist / maxDist;
          ctx.strokeStyle = `rgba(124, 58, 237, ${(opacity * 0.5).toFixed(3)})`;
          ctx.lineWidth = 0.6;
          ctx.beginPath();
          ctx.moveTo(particles[i].x, particles[i].y);
          ctx.lineTo(particles[j].x, particles[j].y);
          ctx.stroke();
        }
      }
    }

    for (const p of particles) {
      ctx.fillStyle = `rgba(148, 163, 184, ${p.brightness.toFixed(2)})`;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fill();
    }

    frameId = requestAnimationFrame(animate);
  }

  // Cleanup on HTMX page swap (prevents memory leaks with hx-boost)
  document.addEventListener('htmx:beforeSwap', function cleanup() {
    cancelAnimationFrame(frameId);
    window.removeEventListener('resize', resize);
    document.removeEventListener('htmx:beforeSwap', cleanup);
  });

  init();
  animate();
}
