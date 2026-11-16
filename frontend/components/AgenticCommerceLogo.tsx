import React from 'react';

export const AgenticCommerceLogo = ({
  className = 'w-6 h-6',
}: {
  className?: string;
  fill?: string;
}) => (
  <svg
    viewBox="0 0 500 500"
    xmlns="http://www.w3.org/2000/svg"
    className={className}
    role="img"
    aria-label="Agentic Commerce Logo"
  >
<defs>
<clipPath id="agentic-3d-cart-badgeClip"><rect width="500" height="500" rx="90"/></clipPath>
<linearGradient id="agentic-3d-cart-chassisSideGrad">
<stop offset="0" stopColor="#00F0FF"/><stop offset=".5" stopColor="#7C3AED"/><stop offset="1" stopColor="#FF2E93"/>
</linearGradient>
<linearGradient id="agentic-3d-cart-chassisFrontGrad">
<stop offset="0" stopColor="#FF2E93"/><stop offset=".5" stopColor="#FFB800"/><stop offset="1" stopColor="#FF5500"/>
</linearGradient>
<linearGradient id="agentic-3d-cart-sideWallFill">
<stop offset="0" stopColor="#090E26"/><stop offset=".5" stopColor="#12133D"/><stop offset="1" stopColor="#1F1545"/>
</linearGradient>
<linearGradient id="agentic-3d-cart-frontFaceFill">
<stop offset="0" stopColor="#2D0D42"/><stop offset="1" stopColor="#180B2E"/>
</linearGradient>
<linearGradient id="agentic-3d-cart-topBevelGrad">
<stop offset="0" stopColor="#00F0FF"/><stop offset=".5" stopColor="#E0F2FE"/><stop offset="1" stopColor="#38BDF8"/>
</linearGradient>
<linearGradient id="agentic-3d-cart-sideBevelGrad">
<stop offset="0" stopColor="#0043D1"/><stop offset=".5" stopColor="#FF6B00"/><stop offset="1" stopColor="#FFB800"/>
</linearGradient>
<linearGradient id="agentic-3d-cart-slatForeGrad" y2="1">
<stop offset="0" stopColor="#00F0FF"/><stop offset=".5" stopColor="#EC4899"/><stop offset="1" stopColor="#FF6B00"/>
</linearGradient>
<linearGradient id="agentic-3d-cart-slatBackGrad" y2="1">
<stop offset="0" stopColor="#1E1B4B"/><stop offset=".5" stopColor="#701A75"/><stop offset="1" stopColor="#3B0764"/>
</linearGradient>
<linearGradient id="agentic-3d-cart-railGrad">
<stop offset="0" stopColor="#00F0FF"/><stop offset=".45" stopColor="#FF007F"/><stop offset="1" stopColor="#FF6B00"/>
</linearGradient>
<linearGradient id="agentic-3d-cart-railBackGrad">
<stop offset="0" stopColor="#0369A1"/><stop offset=".5" stopColor="#9D174D"/><stop offset="1" stopColor="#C2410C"/>
</linearGradient>
<linearGradient id="agentic-3d-cart-handleGrad">
<stop offset="0" stopColor="#00F0FF"/><stop offset=".6" stopColor="#3B82F6"/><stop offset="1" stopColor="#8B5CF6"/>
</linearGradient>
</defs>
<g clipPath="url(#agentic-3d-cart-badgeClip)">
<rect width="500" height="500" fill="#07091E"/>
<g fill="#0D152E">
<polygon points="0,480 0,420 460,0 520,0" opacity=".6"/>
<polygon points="0,380 0,310 350,0 420,0" opacity=".45"/>
<polygon points="0,270 0,200 240,0 310,0" opacity=".5"/>
<polygon points="0,160 0,90 130,0 200,0" opacity=".35"/>
<polygon points="60,500 130,500 500,160 500,90" opacity=".4"/>
</g>
<line x1="0" y1="450" x2="500" y2="50" stroke="#1E294A" strokeWidth="2" opacity=".4"/>
<line x1="0" y1="350" x2="437" y2="0" stroke="#1E294A" strokeWidth="1.5" opacity=".3"/>
</g>
<rect width="500" height="500" rx="90" fill="none" stroke="#1E293B" strokeWidth="4"/>

{/* LAYER 2: Unified -10 deg Vanishing-Point Speed Streaks (18 parallel streaks) */}
<g strokeLinecap="round">
<g stroke="#00F0FF"><line x1="25" y1="145" x2="160" y2="121" strokeWidth="3" opacity=".8"/>
<line x1="180" y1="118" x2="230" y2="109" strokeWidth="3" opacity=".85"/>
<line x1="70" y1="230" x2="260" y2="196" strokeWidth="8" opacity=".9"/>
<line x1="20" y1="305" x2="185" y2="276" strokeWidth="5" opacity=".85"/>
<line x1="205" y1="272" x2="265" y2="262" strokeWidth="5" opacity=".85"/>
<line x1="80" y1="375" x2="285" y2="339" strokeWidth="8" opacity=".85"/>
<line x1="250" y1="345" x2="305" y2="335" strokeWidth="7" opacity=".8"/></g>
<g stroke="#FF007F"><line x1="50" y1="175" x2="210" y2="147" strokeWidth="5" opacity=".75"/>
<line x1="230" y1="143" x2="275" y2="135" strokeWidth="5" opacity=".8"/>
<line x1="35" y1="255" x2="195" y2="227" strokeWidth="4" opacity=".8"/>
<line x1="215" y1="223" x2="280" y2="212" strokeWidth="5" opacity=".85"/>
<line x1="45" y1="330" x2="240" y2="296" strokeWidth="6" opacity=".8"/>
<line x1="40" y1="400" x2="235" y2="366" strokeWidth="5" opacity=".8"/></g>
<g stroke="#FF5500"><line x1="30" y1="205" x2="175" y2="179" strokeWidth="4" opacity=".85"/>
<line x1="195" y1="176" x2="255" y2="165" strokeWidth="4" opacity=".9"/>
<line x1="65" y1="280" x2="270" y2="244" strokeWidth="9" opacity=".95"/>
<line x1="30" y1="355" x2="210" y2="323" strokeWidth="4" opacity=".75"/>
<line x1="60" y1="420" x2="265" y2="384" strokeWidth="6" opacity=".75"/></g>
</g>

{/* LAYER 3: 3D V-Frame Undercarriage & Perspective Cylinder Wheels */}
<g>
{/* Far-Side Secondary V-Rail */}
<line x1="220" y1="325" x2="380" y2="355" stroke="url(#agentic-3d-cart-railBackGrad)" strokeWidth="9" strokeLinecap="round"/>
{/* Rear Upright from basket to rail */}
<line x1="180" y1="290" x2="165" y2="345" stroke="url(#agentic-3d-cart-railGrad)" strokeWidth="13" strokeLinecap="round"/>
{/* Foreground Lower Rail (Open Cantilever at front: no vertical pole!) */}
<line x1="165" y1="345" x2="380" y2="355" stroke="url(#agentic-3d-cart-railGrad)" strokeWidth="14" strokeLinecap="round"/>

{/* Caster Forks */}
<polygon points="160,342 175,378 185,342" fill="#1E293B" stroke="#00F0FF" strokeWidth="2.5" strokeLinejoin="round"/>
<polygon points="268,348 280,383 292,350" fill="#1E293B" stroke="#FF007F" strokeWidth="2.5" strokeLinejoin="round"/>

{/* Skid Friction Streaks Under Wheels */}
<polygon points="175,401 240,390 195,403" fill="#FF5500" opacity=".95"/>
<polygon points="280,408 350,396 305,410" fill="#FFB800" opacity=".95"/>

{/* Rear 3/4 Perspective Cylinder Wheel at (175, 380) */}
<g>
<path d="M 170 359 C 182 359 192 368 192 380 C 192 392 182 401 170 401 L 175 403 C 187 403 197 394 197 382 C 197 370 187 361 175 361 Z" fill="#0A0F1D"/>
<circle cx="175" cy="380" r="22" fill="#0F172A" stroke="#1E293B" strokeWidth="3"/>
<circle cx="175" cy="380" r="15" fill="none" stroke="#FF007F" strokeWidth="3.5"/>
<circle cx="175" cy="380" r="7" fill="#00F0FF"/>
<circle cx="175" cy="380" r="2.5" fill="#FFFFFF"/>
</g>

{/* Front 3/4 Perspective Cylinder Wheel at (280, 385) */}
<g>
<path d="M 275 362 C 288 362 299 372 299 385 C 299 398 288 408 275 408 L 280 410 C 293 410 304 400 304 387 C 304 374 293 364 280 364 Z" fill="#0A0F1D"/>
<circle cx="280" cy="385" r="24" fill="#0F172A" stroke="#1E293B" strokeWidth="3"/>
<circle cx="280" cy="385" r="17" fill="none" stroke="#FF6B00" strokeWidth="3.5"/>
<circle cx="280" cy="385" r="8" fill="#00F0FF"/>
<circle cx="280" cy="385" r="3" fill="#FFFFFF"/>
</g>
</g>

{/* LAYER 4: 3D Basket Body & Dual-Layer Perspective Grille */}
<g strokeLinejoin="round">
{/* Basket Faces Solid Base */}
<polygon points="150,140 340,110 315,275 180,290" fill="url(#agentic-3d-cart-sideWallFill)"/>
<polygon points="340,110 425,135 395,290 315,275" fill="url(#agentic-3d-cart-frontFaceFill)"/>

{/* Grille Layer 1: Dark Back-Wall Depth Slats (Opposing Slant down-left) */}
<g stroke="url(#agentic-3d-cart-slatBackGrad)" strokeWidth="7" strokeLinecap="round" opacity=".85">
<line x1="200" y1="132" x2="170" y2="285"/>
<line x1="235" y1="126" x2="205" y2="281"/>
<line x1="270" y1="121" x2="240" y2="277"/>
<line x1="305" y1="115" x2="275" y2="273"/>
<line x1="340" y1="110" x2="310" y2="270"/>
</g>

{/* Grille Layer 2: Bright Foreground Slats (Slanting down-right) */}
<g stroke="url(#agentic-3d-cart-slatForeGrad)" strokeWidth="8" strokeLinecap="round">
<line x1="185" y1="134" x2="205" y2="287"/>
<line x1="222" y1="128" x2="232" y2="284"/>
<line x1="260" y1="122" x2="258" y2="281"/>
<line x1="298" y1="116" x2="285" y2="278"/>
<line x1="330" y1="112" x2="310" y2="275"/>
{/* Front prow slats */}
<line x1="368" y1="118" x2="342" y2="280"/>
<line x1="398" y1="127" x2="370" y2="285"/>
</g>

{/* 2 Solid Thick Horizontal Cross-Rails (Dividing Basket into 3 Rows) */}
<g strokeLinecap="round">
{/* Row 1 Cross-Rails */}
<line x1="158" y1="190" x2="332" y2="165" stroke="url(#agentic-3d-cart-sideBevelGrad)" strokeWidth="9"/>
<line x1="332" y1="165" x2="415" y2="187" stroke="url(#agentic-3d-cart-sideBevelGrad)" strokeWidth="9"/>
{/* Row 2 Cross-Rails */}
<line x1="169" y1="240" x2="323" y2="220" stroke="url(#agentic-3d-cart-sideBevelGrad)" strokeWidth="9"/>
<line x1="323" y1="220" x2="405" y2="242" stroke="url(#agentic-3d-cart-sideBevelGrad)" strokeWidth="9"/>
</g>

{/* 3D-Beveled Outer Beams (14px-18px Thick Polygons) */}
{/* Side Top Rim */}
<polygon points="144,136 342,104 340,116 148,146" fill="url(#agentic-3d-cart-topBevelGrad)"/>
{/* Front Top Rim */}
<polygon points="342,104 429,129 423,139 340,116" fill="url(#agentic-3d-cart-sideBevelGrad)"/>
{/* Side Bottom Rim */}
<polygon points="176,284 316,269 314,281 182,296" fill="url(#agentic-3d-cart-sideBevelGrad)"/>
{/* Front Bottom Rim (Cantilevered: no downward pole!) */}
<polygon points="316,269 397,284 393,296 314,281" fill="url(#agentic-3d-cart-sideBevelGrad)"/>
{/* Rear Spine Vertical Beam */}
<polygon points="144,136 156,140 186,294 176,290" fill="url(#agentic-3d-cart-topBevelGrad)"/>
{/* Front Prow Vertical Corner Beam */}
<polygon points="423,137 431,135 401,294 393,290" fill="url(#agentic-3d-cart-sideBevelGrad)"/>
{/* Center Seam Bevel */}
<polygon points="337,112 343,110 318,277 312,275" fill="url(#agentic-3d-cart-topBevelGrad)"/>
</g>

{/* LAYER 5: Integrated Aerodynamic Rear Handle Loop */}
<g strokeLinecap="round">
<path d="M 152 142 C 130 138 112 132 112 145 C 112 160 135 178 160 195" fill="none" stroke="url(#agentic-3d-cart-handleGrad)" strokeWidth="14"/>
<path d="M 150 140 C 132 136 116 132 116 144 C 116 156 136 173 158 190" fill="none" stroke="#FFFFFF" strokeWidth="3.5" opacity=".85"/>
</g>

{/* LAYER 6: Single Jagged Impact Starburst at (375,355) (Zero Circles, Zero Top Stars) */}
<g>
<polygon points="440,355 400,360 421,374 392,366 428,408 391,378 392,397 379,373 375,435 369,384 354,406 363,373 326,404 353,369 331,373 356,359 303,355 349,350 327,335 358,343 320,300 359,331 357,313 371,335 375,287 380,330 396,305 387,337 429,301 398,339 416,338 393,351" fill="#FF5500"/>
<polygon points="421,367 391,364 402,382 382,367 388,405 375,375 366,388 368,366 336,394 356,366 336,365 360,355 327,342 359,346 350,330 368,343 361,303 375,335 385,318 382,342 410,320 391,346 409,346 388,355" fill="#FFD600"/>
<polygon points="401,370 381,363 381,376 374,363 359,383 365,362 356,360 368,354 346,338 367,345 369,332 376,346 389,331 384,348 395,350 383,356" fill="#FFFFFF"/>
<polygon points="455,340 468,338 460,344 448,345" fill="#FFD600"/>
<polygon points="475,322 490,319 480,326 468,328" fill="#FF5500"/>
<polygon points="438,380 448,382 440,388 430,385" fill="#FF007F"/>
<polygon points="458,365 470,363 462,370 450,371" fill="#FFFFFF"/>
<polygon points="425,315 435,313 428,320 418,321" fill="#FFD600"/>
<polygon points="410,405 422,408 414,414 402,410" fill="#FF5500"/>
<polygon points="470,350 484,347 475,355 462,357" fill="#FFD600"/>
<polygon points="395,420 405,423 398,428 388,424" fill="#00F0FF"/>
<polygon points="442,300 452,298 445,305 435,306" fill="#FFFFFF"/>
</g>
  </svg>
);
