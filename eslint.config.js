import js from '@eslint/js';
import globals from 'globals';

export default [
    { ignores: ['node_modules/', '.venv/'] },
    js.configs.recommended,
    {
        // The dashboard's scripts: one plain browser script per page (static/js/<page>.js),
        // loaded with <script src>, so functions are page globals and no modules are shared.
        files: ['static/js/**/*.js'],
        languageOptions: { ecmaVersion: 2024, sourceType: 'script', globals: globals.browser },
        rules: {
            'no-unused-vars': ['error', { argsIgnorePattern: '^_', varsIgnorePattern: '^_' }],
            'no-var': 'error',
            'prefer-const': 'error',
            eqeqeq: ['error', 'always', { null: 'ignore' }], // `x == null` means null or undefined
            'no-throw-literal': 'error',
            'no-console': ['error', { allow: ['info', 'warn', 'error'] }]
        }
    },
    {
        files: ['eslint.config.js'],
        languageOptions: { sourceType: 'module', globals: globals.node }
    }
];
