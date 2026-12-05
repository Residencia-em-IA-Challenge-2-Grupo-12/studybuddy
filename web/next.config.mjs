/** @type {import('next').NextConfig} */
// standalone: o build já traz o servidor e só as dependências usadas (imagem do web/Dockerfile)
const nextConfig = { output: "standalone" };
export default nextConfig;
