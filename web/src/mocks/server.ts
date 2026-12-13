import { setupServer } from 'msw/node';
import { http, HttpResponse } from 'msw';
import { handlers } from './handlers';

export const server = setupServer(
  // Berkas batas (A-P5-009) tidak ada di git: default di test = tidak tersedia. Test yang butuh menimpanya.
  http.get(
    '*/boundaries/provinces-simplified.geojson',
    () => new HttpResponse(null, { status: 404 }),
  ),
  ...handlers,
);
