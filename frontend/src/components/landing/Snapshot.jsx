import React from 'react';

const DIR = '/snapshots/v3';
// Natural sizes, so the page does not jump while pictures load.
const SIZES = {
  markets: [2000, 1128], chart: [1600, 1214], phone: [780, 1600], screentable: [1600, 588], althistory: [1600, 995],
  radar: [1600, 392], 'radar-m': [1242, 604], automation: [795, 884], widget: [676, 708],
};

/** A screenshot of the app in the visitor's theme. `phone` names a tighter crop for small screens. */
export default function Snapshot({ name, phone, alt, theme, eager = false, className = '' }) {
  const mode = theme === 'dark' ? 'dark' : 'light';
  const [width, height] = SIZES[name];
  const [pw, ph] = SIZES[phone] || [];
  return (
    <picture className="contents">
      {phone ? <source media="(max-width: 639px)" srcSet={`${DIR}/${phone}-${mode}.webp`} width={pw} height={ph} /> : null}
      <img src={`${DIR}/${name}-${mode}.webp`} alt={alt} width={width} height={height}
        loading={eager ? 'eager' : 'lazy'} decoding="async" className={`block h-auto ${className}`} />
    </picture>
  );
}
