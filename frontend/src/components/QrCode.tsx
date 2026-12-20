// QR-code voor een authenticator-app (otpauth://). qrcode-generator laadt pas als er een QR-code op het
// scherm komt (backlog 267): zo zit het niet in de download van Mijn kluis. De sleutel staat er altijd
// als tekst naast, dus ook zonder QR-code kan je verder.
import { useEffect, useState } from "react";
import { t } from "../i18n";

export function QrCode({ text, alt, className, size }: { text: string; alt: string; className?: string; size?: number }) {
  const [src, setSrc] = useState<{ text: string; url: string } | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    import("qrcode-generator").then(
      ({ default: qrcode }) => {
        const qr = qrcode(0, "M");
        qr.addData(text);
        qr.make();
        if (live) setSrc({ text, url: qr.createDataURL(5, 2) });
      },
      () => live && setFailed(true),
    );
    return () => {
      live = false;
    };
  }, [text]);
  if (src?.text === text) return <img className={className} src={src.url} alt={alt} width={size} height={size} />;
  return <p className="muted small">{failed ? t("ui.qrCode.theQrCodeDidnT") : t("ui.qrCode.loadingQrCode")}</p>;
}
