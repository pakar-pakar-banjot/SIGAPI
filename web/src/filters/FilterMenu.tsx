import { useEffect, useRef, type ReactNode } from 'react';

interface Props {
  /** Label kecil di atas nilai (mis. "Confidence"). */
  label: string;
  /** Ringkasan pilihan saat ini, tampil di kolom yang tertutup (mis. "Semua kelas"). */
  value: string;
  children: ReactNode;
}

/**
 * Kolom filter ringkas: label + nilai + panah; pilihan lengkap (checkbox/radio/tanggal) muncul
 * sebagai dropdown. `<details>` menjaga semantik dan keyboard (Enter/Spasi membuka); klik di luar
 * atau Escape menutupnya. Isi tetap ada di DOM saat tertutup supaya kontrol tetap bisa dijangkau
 * lewat peran/label.
 */
export default function FilterMenu({ label, value, children }: Props) {
  const ref = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    const close = (event: Event) => {
      const node = ref.current;
      if (!node?.open) return;
      if (event.type === 'keydown') {
        if ((event as KeyboardEvent).key !== 'Escape') return;
        node.open = false;
        node.querySelector('summary')?.focus();
        return;
      }
      if (!node.contains(event.target as Node)) node.open = false;
    };
    document.addEventListener('click', close);
    document.addEventListener('keydown', close);
    return () => {
      document.removeEventListener('click', close);
      document.removeEventListener('keydown', close);
    };
  }, []);

  return (
    <details ref={ref} className="fb fb-menu">
      <summary>
        <small>{label}</small>
        <span className="fb-menu__value">{value}</span>
      </summary>
      <div className="fb-menu__panel">{children}</div>
    </details>
  );
}
