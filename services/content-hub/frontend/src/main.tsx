import React, { useEffect } from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, useLocation } from "react-router-dom";
import { registerSW } from "virtual:pwa-register";

import App from "./App";
import { AuthProvider } from "./hooks/useAuth";
import { RolePreviewProvider } from "./hooks/useRolePreview";
import { ShopApp } from "./pages/ShopApp";
import "./i18n";
import "./styles.css";
import "./styles/marketing.css";

const DEFAULT_SHOP_HOSTS = ["fuckco2.shop", "www.fuckco2.shop"];

function isShopHost(): boolean {
  const host = window.location.hostname.toLowerCase();
  if (DEFAULT_SHOP_HOSTS.includes(host)) {
    return true;
  }
  // Allow local preview via ?shop=1 or path /shop when developing
  const params = new URLSearchParams(window.location.search);
  if (params.get("shop") === "1") {
    return true;
  }
  return false;
}

function applyHostChrome(shop: boolean) {
  document.documentElement.lang = document.documentElement.lang || "en";
  if (shop) {
    document.title = "FuckCo2 Shop";
    const appleTitle = document.querySelector('meta[name="apple-mobile-web-app-title"]');
    if (appleTitle) appleTitle.setAttribute("content", "FuckCo2");
    let manifest = document.querySelector('link[rel="manifest"]') as HTMLLinkElement | null;
    if (!manifest) {
      manifest = document.createElement("link");
      manifest.rel = "manifest";
      document.head.appendChild(manifest);
    }
    manifest.href = "/manifest-shop.webmanifest";
  }
}

const shop = isShopHost();
applyHostChrome(shop);

// React Router's client-side navigation doesn't reset window scroll on its
// own (unlike a full page load) - without this, clicking a nav link while
// scrolled down on the previous page lands on the new page still scrolled
// down instead of at the top.
function ScrollToTop() {
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);
  return null;
}

registerSW({
  immediate: true,
});

const Root = shop ? ShopApp : App;

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <ScrollToTop />
      {shop ? (
        <Root />
      ) : (
        <AuthProvider>
          <RolePreviewProvider>
            <Root />
          </RolePreviewProvider>
        </AuthProvider>
      )}
    </BrowserRouter>
  </React.StrictMode>,
);
