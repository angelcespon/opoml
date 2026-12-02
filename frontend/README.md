# OpoML web

React + Vite + TypeScript frontend of OpoML. It only shows data: all the logic
lives in the API.

## Run it

Node 26 (for example with nvm).

```bash
npm install
npm run dev      # http://localhost:5173
npm test
npm run lint
npm run build
```

## Style

Every colour, type size, radius and shadow is a token in `src/theme.css`;
components only use them by name. The tests check the contrast of each text
colour in both themes and reject literal values in components.
