import { createServerClient } from '@supabase/ssr'
import { NextResponse, type NextRequest } from 'next/server'

export async function middleware(request: NextRequest) {
  let response = NextResponse.next({
    request: {
      headers: request.headers,
    },
  })

  const supabase = createServerClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!,
    {
      cookies: {
        getAll() {
          return request.cookies.getAll()
        },
        setAll(cookiesToSet) {
          cookiesToSet.forEach(({ name, value, options }) => {
            request.cookies.set(name, value)
          })
          response = NextResponse.next({
            request: {
              headers: request.headers,
            },
          })
          cookiesToSet.forEach(({ name, value, options }) =>
            response.cookies.set(name, value, options)
          )
        },
      },
    }
  )

  // This logic is applied to all paths in the matcher.
  // We can protect specific routes here if needed.
  if (request.nextUrl.pathname.startsWith('/chat')) {
      // You could add logic here to redirect unauthenticated users if you
      // wanted to protect the /chat route server-side.
      // For now, we let the client-side logic in ChatPage handle it.
  }

  try {
    await supabase.auth.getUser()
  } catch (e) {
    // Suppress errors during auth check (e.g. network issues) to prevent app crash
    console.error("Middleware auth check failed:", e)
  }

  return response
}

export const config = {
  matcher: [
    /*
     * Match all request paths except for the ones starting with:
     * - _next/static (static files)
     * - _next/image (image optimization files)
     * - favicon.ico (favicon file)
     * - / (the root landing page, which is public)
     * - /auth/auth-code-error (the error page, which is public)
     */
    '/((?!_next/static|_next/image|favicon.ico|auth/auth-code-error|$|.*\\.(?:svg|png|jpg|jpeg|gif|webp)$).*)',
  ],
}
