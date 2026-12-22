import {defineConfig} from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
export default defineConfig({base:'/ui/',plugins:[react(),tailwindcss()],server:{proxy:{'/api':'http://127.0.0.1:8080','/health':'http://127.0.0.1:8080'}},build:{sourcemap:false,rollupOptions:{output:{manualChunks(id){if(id.includes('/node_modules/')){if(id.includes('/recharts/')||id.includes('/d3-')||id.includes('/victory-vendor/'))return 'charts';if(id.includes('/motion/')||id.includes('/framer-motion/')||id.includes('/motion-dom/')||id.includes('/motion-utils/'))return 'motion';}}}}}})
