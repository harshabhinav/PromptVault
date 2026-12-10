import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.tsx'
import './index.css'

// SPA fallback restore: if the user landed here via /404.html after
// hitting a deep link (e.g. /login) that the static host 404s on,
// 404.html saved the real path in sessionStorage and redirected to /.
// Restore the URL before React Router mounts so it can route correctly.
;(function () {
  try {
    const saved = sessionStorage.getItem("pv-spa-redirect");
    if (saved && saved !== "/") {
      sessionStorage.removeItem("pv-spa-redirect");
      history.replaceState(null, "", saved);
    }
  } catch {}
})();

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
